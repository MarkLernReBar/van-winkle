"""Forms as customers really draw them: where the questions are, where the answers go, and that nothing else changes."""
import io, json, os, re, unittest, zipfile
from xml.sax.saxutils import escape

from test_answers import A, Case, files

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
X = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
ASK = ["Do you encrypt stored data?", "Do you test your backups?", "Is access reviewed every quarter?"]
SHALL = ["The system shall encrypt all data at rest.", "The system shall keep an audit log of every change.", "The vendor shall report a breach within two days."]


def zipped(parts):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in parts.items():
            z.writestr(k, v)
    return b.getvalue()


def p(text="", style=""):
    """A paragraph. Text that starts with < goes in as it is."""
    st = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{st}" + (text if text.startswith("<") else f'<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r>' if text else "") + "</w:p>"


def table(*rows, wide=()):
    """Rows of cells. A cell is a text, or a list of paragraphs. wide: rows that are one cell across the table."""
    n = max(map(len, rows))
    out = ""
    for i, row in enumerate(rows):
        span = f'<w:tcPr><w:gridSpan w:val="{n}"/></w:tcPr>' if i in wide else ""
        out += "<w:tr>" + "".join(f"<w:tc>{span}" + "".join(x if x.startswith("<w:p>") else p(x) for x in (c if isinstance(c, list) else [c])) + "</w:tc>" for c in row) + "</w:tr>"
    return f"<w:tbl>{out}</w:tbl>" + p()


def docx(*body):
    styles = "".join(f'<w:style w:type="paragraph" w:styleId="H{i}"><w:name w:val="heading {i}"/></w:style>' for i in (1, 2, 3))
    return zipped({"[Content_Types].xml": "<Types/>", "word/styles.xml": f"<w:styles {W}>{styles}</w:styles>", "word/document.xml": f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{"".join(body)}</w:body></w:document>'})


def xlsx(*sheets, names=("Form", "Lists", "More")):
    """Sheets as (rows, extra xml). A cell is a text, None, ("=", formula, value) or (text, style number)."""
    parts, tabs, rels = {"[Content_Types].xml": "<Types/>"}, "", ""
    for i, (rows, more) in enumerate(sheets, 1):
        body = ""
        for r, row in enumerate(rows, 1):
            body += f'<row r="{r}">'
            for c, v in enumerate(row, 1):
                at = f"{A.letter(c)}{r}"
                if isinstance(v, tuple) and v[0] == "=":
                    body += f'<c r="{at}"><f>{escape(v[1])}</f><v>{v[2]}</v></c>'
                elif v is not None:
                    v, s = v if isinstance(v, tuple) else (v, 0)
                    body += f'<c r="{at}" s="{s}" t="inlineStr"><is><t xml:space="preserve">{escape(v)}</t></is></c>'
            body += "</row>"
        parts[f"xl/worksheets/sheet{i}.xml"] = f"<worksheet {X}><sheetData>{body}</sheetData>{more}</worksheet>"
        tabs += f'<sheet name="{names[i - 1]}" sheetId="{i}" r:id="rId{i}"/>'
        rels += f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml"/>'
    parts["xl/workbook.xml"] = f"<workbook {X}><sheets>{tabs}</sheets></workbook>"
    parts["xl/_rels/workbook.xml.rels"] = f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}<Relationship Id="s" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>'
    parts["xl/styles.xml"] = f'<styleSheet {X}><fonts><font><name val="Calibri"/></font><font><name val="Wingdings"/></font></fonts><cellXfs><xf fontId="0"/><xf fontId="1"/></cellXfs></styleSheet>'
    return zipped(parts)


def menu(ref, f):
    return f'<dataValidations count="1"><dataValidation type="list" sqref="{ref}"><formula1>{escape(f)}</formula1></dataValidation></dataValidations>'


def merged(*refs):
    return f'<mergeCells count="{len(refs)}">' + "".join(f'<mergeCell ref="{r}"/>' for r in refs) + "</mergeCells>"


def paragraphs(path):
    """Every paragraph of a Word file, as text."""
    x = zipfile.ZipFile(path).read("word/document.xml").decode()
    return [re.sub(r"<[^>]+>", "", re.sub(r'<w:sym [^>]*w:char="(\w+)"/>', r"{\1}", y)).replace("&amp;", "&") for y in re.findall(r"<w:p>(.*?)</w:p>", x, re.S)]


def cells(path):
    x = zipfile.ZipFile(path).read("xl/worksheets/sheet1.xml").decode()
    out = {}
    for ref, body in re.findall(r'<c r="([A-Z]+\d+)"[^>]*?(?:/>|>(.*?)</c>)', x, re.S):
        v = "".join(re.findall(r"<t[^>]*>(.*?)</t>|<v>(.*?)</v>", body, re.S)[0]) if re.search("<[tv][ >]", body) else ""
        if v:
            out[ref] = v
    return out


class Forms(Case):
    n = 0

    def setUp(self):
        super().setUp()
        self.run_("add", "--q", "Do you do this?", "--a", "Yes, we do this.", "--by", "Sam")

    def open(self, data, *more, ok=True):
        self.n += 1
        kind = "csv" if isinstance(data, str) else "xlsx" if b"xl/workbook" in data else "docx"
        self.file = self.temp(f"f{self.n}.{kind}", data)
        self.said = self.run_("open", self.file, "--customer", f"Meridian {self.n}", "--name", f"j{self.n}", *more, ok=ok)
        return list(self.job(f"j{self.n}").values()) if ok and "--look" not in more else self.said

    def done(self, picks=None, words=True):
        """Answers everything that is open, and gives back what changed in the file."""
        j, L = f"j{self.n}", []
        for q in self.job(j).values():
            if q["state"] == "open":
                L.append({"n": q["n"], "from": ["A1"], **({"pick": (picks or {}).get(q["n"], (q.get("options") or q.get("hint") or ["Yes"])[0])} if q.get("choice") else {}), **({"answer": f"Yes, we do this {'!' * q['n']}"} if q.get("text") and words else {})})
        self.fill(j, *L)
        self.run_("approve", j, *[d["n"] for d in L], "--by", "Sam")
        self.out = os.path.join(os.path.dirname(self.file), "out" + os.path.basename(self.file))
        self.exported = self.run_("export", j, "--out", self.out)
        if self.out.endswith("xlsx"):
            a, b = cells(self.file), cells(self.out)
            return {k: b.get(k, "") for k in sorted({*a, *b}) if a.get(k) != b.get(k)}
        return paragraphs(self.out)

    # --- the right box ---

    def test_box_after_the_word(self):
        qs = self.open(docx(table(["No.", "Question", "Response"], *([str(i), t, "Yes ☐   No ☐"] for i, t in enumerate(ASK, 1)))))
        self.assertEqual(qs[0]["options"], ["Yes", "No"])
        got = self.done({1: "Yes", 2: "No", 3: "Yes"})
        self.assertEqual([x for x in got if "☐" in x], ["Yes ☒   No ☐", "Yes ☐   No ☒", "Yes ☒   No ☐"])

    def test_box_after_the_word_in_running_text(self):
        for one in (lambda t: [p(t), p("Yes ☐   No ☐")], lambda t: [p(t + "  Yes ☐   No ☐")]):
            qs = self.open(docx(*(x for t in ASK for x in one(t))))
            self.assertEqual([q["q"] for q in qs], ASK)
            got = " ".join(self.done({1: "No", 2: "Yes", 3: "No"}, words=False))
            self.assertEqual(re.findall("Yes .   No .", got), ["Yes ☐   No ☒", "Yes ☒   No ☐", "Yes ☐   No ☒"])

    def test_picture_font_boxes_in_word(self):
        box = '<w:r><w:sym w:font="Wingdings" w:char="F0A8"/></w:r><w:r><w:t xml:space="preserve"> %s </w:t></w:r>'
        self.open(docx(table(["No.", "Question", "Response"], *([str(i), t, [p(box % "Yes" + box % "No")]] for i, t in enumerate(ASK, 1)))))
        self.assertEqual([x for x in self.done({1: "Yes", 2: "No", 3: "No"}) if "{" in x], ["{F0FE} Yes {F0A8} No ", "{F0A8} Yes {F0FE} No ", "{F0A8} Yes {F0FE} No "])

    def test_picture_font_boxes_in_excel(self):
        self.open(xlsx(([["No.", "Question", "Yes", "No", "Comments"]] + [[str(i), t, ("o", 1), ("o", 1)] for i, t in enumerate(ASK, 1)], "")))
        got = self.done({1: "Yes", 2: "No", 3: "Yes"})
        self.assertEqual({k for k, v in got.items() if v == "þ"}, {"C2", "D3", "C4"})

    def test_columns_to_tick_whatever_they_are_called(self):
        for names in (["Yes", "In-Part", "No", "N/A"], ["Meets", "Partially Meets", "Does Not Meet"], ["Fully", "Partially", "Not at all"], ["Standard", "Custom", "Not available"], ["C", "PC", "NC"], ["Yes", "No", "Planned (give date)"], ["Full", "Partial", "None"]):
            with self.subTest(names):
                qs = self.open(xlsx(([["No.", "Requirement", *names, "Comments"]] + [[str(i), t] for i, t in enumerate(SHALL, 1)], "")))
                self.assertEqual([q["options"] for q in qs], [names] * 3)
                got = self.done({1: names[0], 2: names[1], 3: names[-1]})
                last = A.letter(3 + len(names))
                self.assertEqual({k: v for k, v in got.items() if v == "X"}, {"C2": "X", "D3": "X", f"{A.letter(2 + len(names))}4": "X"})
                self.assertEqual({k for k, v in got.items() if v != "X"}, {f"{last}{r}" for r in (2, 3, 4)})

    def test_headings_in_two_rows(self):
        self.open(xlsx(([["No.", "Question", "Response", None, None, "Comments"], [None, None, "Yes", "No", "N/A"]] + [[str(i), t] for i, t in enumerate(ASK, 1)], merged("C1:E1"))))
        self.assertEqual({k for k, v in self.done({1: "No", 2: "Yes", 3: "N/A"}).items() if v == "X"}, {"D3", "C4", "E5"})

    def test_ratings(self):
        qs = self.open(xlsx(([["No.", "Capability", *"012345", "Comments"]] + [[str(i), t] for i, t in enumerate(SHALL, 1)], "")))
        self.assertEqual(qs[0]["options"], list("012345"))
        self.assertEqual({k for k, v in self.done({1: "0", 2: "5", 3: "3"}).items() if v == "X"}, {"C2", "H3", "F4"})

    # --- dropdowns ---

    def test_dropdown_from_a_whole_column(self):
        rows = [["No.", "Question", "Response", "Comments"]] + [[str(i), t] for i, t in enumerate(ASK, 1)]
        lists = ([["Please select"], ["Fully met"], ["Partly met"], ["Not met"]], "")
        for f in ("Lists!$A:$A", "OFFSET(Lists!$A$1,0,0,COUNTA(Lists!$A:$A),1)"):
            qs = self.open(xlsx((rows, menu("C2:C4", f)), lists))
            self.assertEqual(qs[0]["options"], ["Fully met", "Partly met", "Not met"])
            self.fill(f"j{self.n}", {"n": 1, "pick": "Yes", "answer": "Yes.", "from": ["A1"]}, ok=False)

    def test_dropdown_that_cannot_be_read_says_so(self):
        rows = [["No.", "Question", "Response", "Comments"]] + [[str(i), t] for i, t in enumerate(ASK, 1)]
        self.open(xlsx((rows, menu("C2:C4", "INDIRECT(Z9)"))))
        self.assertIn("3 dropdowns can't be read from the file: #1, #2, #3", self.said)
        self.fill("j1", {"n": 1, "pick": "Yes", "answer": "Yes, we do this.", "from": ["A1"]})
        self.assertEqual(self.job("j1")[1]["state"], "check")

    def test_choices_named_in_the_heading(self):
        for head, names in (("Response (F/P/N)", ["F", "P", "N"]), ("Response (Complete / Partial / Not Compliant)", ["Complete", "Partial", "Not Compliant"])):
            self.open(xlsx(([["No.", "Requirement", head, "Comments"]] + [[str(i), t] for i, t in enumerate(SHALL, 1)], "")))
            self.fill(f"j{self.n}", {"n": 1, "pick": "Yes", "answer": "Yes.", "from": ["A1"]}, ok=False)
            self.assertEqual({v for k, v in self.done({1: names[2], 2: names[0], 3: names[1]}).items() if k[0] == "C"}, set(names))

    def test_word_dropdown_from_an_old_form(self):
        dd = '<w:r><w:fldChar><w:ffData><w:ddList><w:listEntry w:val="Choose"/><w:listEntry w:val="Yes"/><w:listEntry w:val="No"/></w:ddList></w:ffData></w:fldChar></w:r>'
        qs = self.open(docx(table(["No.", "Question", "Response", "Comments"], *([str(i), t, [p(dd)], ""] for i, t in enumerate(ASK, 1)))))
        self.assertEqual(qs[0]["options"], ["Yes", "No"])
        self.done({1: "No", 2: "Yes", 3: "No"})
        self.assertEqual(re.findall(r'<w:result w:val="(\d)"', zipfile.ZipFile(self.out).read("word/document.xml").decode()), ["2", "1", "2"])

    # --- blank questions are blank ---

    def test_a_section_title_is_not_an_answer(self):
        qs = self.open(docx(p("SECTION 1: COMPANY"), p("1. Describe your history."), p(), p("2. How many staff do you have?"), p(), p("SECTION 2: SECURITY"), p("3. Do you encrypt stored data?"), p(), p("4. Do you test your backups?"), p()))
        self.assertEqual([(q["state"], q.get("section")) for q in qs], [("open", "SECTION 1: COMPANY")] * 2 + [("open", "SECTION 2: SECURITY")] * 2)

    def test_bullets_belong_to_the_question(self):
        qs = self.open(docx(p("1. Please describe your approach, including:"), p("• the plan"), p("• the people"), p(), p("2. Do you use subcontractors?"), p(), p("3. How do you support customers?"), p()))
        self.assertEqual([q["state"] for q in qs], ["open"] * 3)
        self.assertIn("the people", qs[0]["q"])
        got = self.done()
        self.assertEqual(got[2:4], ["• the people", "Yes, we do this !"])

    def test_placeholders_are_empty(self):
        for x in ("Please select", "-- Select --", "[Insert response here]", "<Vendor to complete>", "Click or tap here to enter text.", "(maximum 250 words)", "Yes / No", "TBD", "-"):
            with self.subTest(x):
                self.assertEqual({q["state"] for q in self.open(xlsx(([["No.", "Question", "Response"]] + [[str(i), t, x] for i, t in enumerate(ASK, 1)], "")))}, {"open"})
        for x in ("No", "N/A", "Select staff only", "Insert keys are rotated"):
            with self.subTest(x):
                self.assertEqual({q["state"] for q in self.open(xlsx(([["No.", "Question", "Response"]] + [[str(i), t, x] for i, t in enumerate(ASK, 1)], "")))}, {"theirs"})
                self.assertIn(f'"{x}"', self.said)

    def test_what_the_customer_decided_is_not_our_answer(self):
        for head in ("Mandatory (Y/N)", "Required?", "Mandatory/Optional"):
            qs = self.open(xlsx(([["No.", "Requirement", head, "Response"]] + [[str(i), t, "Y"] for i, t in enumerate(SHALL, 1)], "")))
            self.assertEqual({q["state"] for q in qs}, {"open"})
            self.assertEqual(set(self.done()), {"D2", "D3", "D4"})

    def test_a_status_worked_out_by_the_form(self):
        qs = self.open(xlsx(([["No.", "Question", "Status", "Response"]] + [[str(i), t, ("=", f'IF(D{i + 1}="","Open","Done")', "Open")] for i, t in enumerate(ASK, 1)], "")))
        self.assertEqual({q["state"] for q in qs}, {"open"})
        self.assertEqual(set(self.done()), {"D2", "D3", "D4"})

    # --- other shapes ---

    def test_a_row_across_the_table(self):
        qs = self.open(docx(table(["Question", "Response"], ["4.2 Controls over reporting and the rules that follow from them"], *([t, ""] for t in ASK), wide=(1,))))
        self.assertEqual([q["q"] for q in qs], ASK)
        self.done()

    def test_room_after_response_in_the_same_cell(self):
        qs = self.open(docx(table(*([[p(t), p("Response:")]] for t in ASK))))
        self.assertEqual([q["q"] for q in qs], ASK)
        got = self.done()
        self.assertEqual(got[:2], [ASK[0], "Response: Yes, we do this !"])
        self.run_("open", self.out, "--customer", "Meridian", "--name", "again")
        self.assertEqual([q["had"] for q in self.job("again").values()], ["Yes, we do this " + "!" * i for i in (1, 2, 3)])

    def test_words_under_the_boxes(self):
        self.open(docx(table(["No.", "Question", "Response"], *([str(i), t, [p("☐ Yes ☐ No"), p("Comments:")]] for i, t in enumerate(ASK, 1)))))
        got = self.done({1: "No"})
        self.assertIn("☐ Yes ☒ No", got)
        self.assertIn("Comments: Yes, we do this !", got)

    def test_response_label_is_kept(self):
        qs = self.open(docx(p("Background"), p("Explain to residents where permits stand."), *(x for t in ASK for x in (p(t), p("Response:"), p()))))
        self.assertEqual([q["q"] for q in qs], ASK)
        self.assertIn("1 other sentence", self.said)
        self.assertEqual(self.done()[2:4], [ASK[0], "Response: Yes, we do this !"])
        self.open(docx(p("Explain to residents where permits stand."), *(x for t in ASK for x in (p(t), p("Response:"), p()))), "--map", "Text:q=A,text=B,rows=1-1")
        self.assertEqual(len(self.job("j2")), 4)

    def test_one_table_for_each_question(self):
        qs = self.open(docx(*(table([t], [""]) for t in ASK)))
        self.assertEqual([(q["q"], q["text"]) for q in qs], [(t, [2, 1]) for t in ASK])
        self.assertEqual([x for x in self.done() if x], [x for i, t in enumerate(ASK, 1) for x in (t, "Yes, we do this " + "!" * i)])

    def test_name_the_person(self):
        self.assertEqual(len(self.open(docx(p("Name the project manager you will assign to this work."), p(), p("Describe your training."), p()))), 2)

    def test_questions_in_a_heading_style(self):
        qs = self.open(docx(*(x for t in ASK for x in (p(t, "H2"), p()))))
        self.assertEqual([q["q"] for q in qs], ASK)
        self.done()

    def test_our_own_word_file_reads_back(self):
        f = self.temp("q.json", json.dumps([{"q": "Data at rest", "section": "Security"}, {"q": "Do you test your backups?", "section": "Security"}]))
        self.run_("open", f, "--customer", "Meridian", "--name", "j0")
        self.fill("j0", *({"n": n, "answer": "Yes, we do this.", "from": ["A1"]} for n in (1, 2)))
        self.run_("approve", "j0", "1", "2", "--by", "Sam")
        self.run_("export", "j0", "--out", self.t + "/ours.docx")
        self.assertIn("Learned 2 new", self.run_("learn", self.t + "/ours.docx", "--customer", "Meridian", "--on", "2026-12-01"))

    def test_company_details(self):
        L = ["Legal name", "Registered address", "Year established", "Contact person"]
        for data in (docx(table(*([t, ""] for t in L))), xlsx(([["Supplier Information"]] + [[t + ":"] for t in L], ""))):
            self.assertEqual([q["q"].strip(":") for q in self.open(data)], L)
            self.done()
        self.assertEqual([q["text"] for q in self.open(docx(table(*[["Company name:", "", "Trading name:", ""], ["Address:", "", "Post code:", ""]])))], [[1, 2], [1, 4], [2, 2], [2, 4]])

    def test_three_references_are_told_apart(self):
        t = lambda n: p(f"Reference {n}") + table(["Contact name", ""], ["Telephone", ""])
        self.assertEqual([q["section"] for q in self.open(docx(t(1), t(2), t(3)))], [f"Reference {n}" for n in "112233"])
        same = table(["Contact name", ""], ["Telephone", ""])
        self.assertEqual(len({(q["section"], q["q"]) for q in self.open(docx(p("References", "H1"), same, same))}), 4)

    def test_bullets_in_a_matrix_are_requirements(self):
        rows = [["#", "Client Requirement", "Compliance Level", "Comments"], ["1", "Scope of work"], [None, SHALL[0]], [None, "• Audit log export"], [None, "• Mobile access"], ["2", "Security"], [None, "• Single sign-on"]]
        self.assertTrue({"• Audit log export", "• Mobile access", "• Single sign-on"} <= {q["q"] for q in self.open(xlsx((rows, "")))})

    def test_answer_row_under_the_question(self):
        rows = [["Supplier questionnaire"], []] + [r for t in ASK for r in ([t], [])]
        self.open(xlsx((rows, merged(*(f"A{r}:F{r}" for r in range(3, 9))))))
        self.assertEqual(set(self.done()), {"A4", "A6", "A8"})
        rows = [["Supplier questionnaire"], []] + [r for t in ASK for r in ([t], ["Response:"])]
        self.open(xlsx((rows, merged(*(f"A{r}:F{r}" for r in (3, 5, 7)), *(f"B{r}:F{r}" for r in (4, 6, 8))))))
        self.assertEqual(set(self.done()), {"B4", "B6", "B8"})

    def test_headings_from_a_computer(self):
        qs = self.open("id,section,question,evidence_to_request,vendor_response\n" + "".join(f"C-{i},Company profile,{t} Please give the detail a reviewer would need.,Product description,\n" for i, t in enumerate(ASK, 1)))
        self.assertEqual([(q["id"], q["q"].split("?")[0] + "?", q["text"]) for q in qs], [(f"C-{i}", t, [i + 1, 5]) for i, t in enumerate(ASK, 1)])

    def test_feature_supported(self):
        qs = self.open(xlsx(([["Ref", "Feature", "Supported?", "Notes"], ["1", "Single sign-on"], ["2", "Audit log export"], ["3", "Mobile access"]], "")))
        self.assertEqual([q["choice"] for q in qs], [[2, 3], [3, 3], [4, 3]])

    def test_a_block_further_down_with_other_columns(self):
        rows = [["Requirement", None, "Response", "Notes"], [SHALL[0]], [SHALL[1]], [], ["Category", "Requirement", "Response", "Notes"], ["Cloud", SHALL[2]], ["Cloud", "The vendor shall patch its servers each month."]]
        qs = self.open(xlsx((rows, "")))
        self.assertEqual([q["q"] for q in qs], SHALL + ["The vendor shall patch its servers each month."])

    def test_the_customers_own_register_is_not_a_form(self):
        rows = [["Rating", "Vendors", "Share"], ["Critical"], ["High"], ["Low"]]
        self.assertIn("no questions", self.open(xlsx((rows, "")), ok=False))

    # --- saying what was and wasn't read ---

    def test_what_was_not_read(self):
        body = [table(["No.", "Question", "Response"], *([str(i), t, ""] for i, t in enumerate(ASK, 1))), p("Price", "H1"), table(["Item", "Year 1"], ["Licence", ""], ["Support", ""]), p("Authorized signature: __________ Date: ______")]
        self.open(docx(*body))
        for o in (self.said, (self.done(), self.exported)[1]):
            self.assertIn("Table 2 (Price): 2 empty cells under Year 1", o)
            self.assertIn("Authorized signature: ____ Date: ____", o)
        self.open(docx(body[0]))
        self.assertNotIn("NOT READ", self.said)

    def test_a_table_with_columns_to_tick_has_nothing_unread(self):
        self.open(docx(table(["No.", "Requirement", "Comply", "Partially Comply", "Does Not Comply", "Comments"], *([str(i), t, "", "", "", ""] for i, t in enumerate(SHALL, 1)))))
        self.assertNotIn("NOT READ", self.said)
        self.done()
        self.assertNotIn("STILL EMPTY", self.exported)

    def test_shall_paragraphs_point_to_rfp(self):
        self.open(docx(*(p(t + " This applies from the first day.") for t in SHALL), p("Do you accept these terms?"), p()))
        self.assertIn("The rfp command lists them all", self.said)

    def test_maps(self):
        one = table(["Item", "Year 1", "Year 2"], ["Licence", "", ""], ["Support", "", ""])
        f = docx(table(["No.", "Question", "Response"], *([str(i), t, ""] for i, t in enumerate(ASK, 1))), one)
        self.assertEqual(len(self.open(f)), 3)
        qs = self.open(f, "--map", "Table 2:q=A,text=B,rows=2-2", "--map", "Table 2:q=A,text=C,rows=3-3")
        self.assertEqual([q["q"] for q in qs], [*ASK, "Licence", "Support"])  # the rest is read as usual, and both maps count
        self.assertEqual(len(self.open(f, "--map", "Table 1:skip", "--map", "Table 2:q=A,text=B,rows=2-3")), 2)
        self.assertIn("cover the same rows", self.open(f, "--map", "Table 2:q=A,text=B,rows=2-3", "--map", "Table 2:q=A,text=C,rows=3-3", ok=False))


if __name__ == "__main__":
    unittest.main()
