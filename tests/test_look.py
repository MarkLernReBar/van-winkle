"""The look of an answer: lists, bold and links, from an old Word file or an export into the customer's file, and never in the way of a check."""
import io, json, os, random, re, shutil, subprocess, unittest, zipfile
from xml.dom import minidom

import test_forms
from test_answers import A, Case, files
from test_forms import ASK, W, docx, p, table, xlsx, zipped

rich = files.rich
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
run = lambda t, more="": f'<w:r>{"<w:rPr>" + more + "</w:rPr>" if more else ""}<w:t xml:space="preserve">{t}</w:t></w:r>'
item = lambda t, num, at=0: f'<w:p><w:pPr><w:numPr><w:ilvl w:val="{at}"/><w:numId w:val="{num}"/></w:numPr></w:pPr>{run(t)}</w:p>'
para = lambda *x: "<w:p>" + "".join(x) + "</w:p>"
NUM = f'<w:numbering {W}><w:abstractNum w:abstractNumId="3"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/></w:lvl><w:lvl w:ilvl="1"><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/></w:lvl></w:abstractNum><w:abstractNum w:abstractNumId="4"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/><w:lvlText w:val="%1)"/></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="3"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="4"/></w:num></w:numbering>'
RELS = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId7" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://trust.lumen.example/a?b=1&amp;c=(2)" TargetMode="External"/></Relationships>'
RICH = "Every day.\n**What is covered:** all of it.\n- Databases\n- Files\n  - Attachments\nThen we test:\n1) Restore\n2) Compare\nSee [our page](https://trust.lumen.example/a)."


def add(data, **parts):
    z = zipfile.ZipFile(io.BytesIO(data))
    L = {n: z.read(n) for n in z.namelist()}
    L.update({k.replace("__", "/").replace("_xml", ".xml").replace("_rels", "_rels"): v for k, v in parts.items()})
    return zipped(L)


def filled(*answers):
    """A form someone answered in Word, with its lists and links."""
    d = docx(table(["No.", "Question", "Response"], *([str(i), q, list(a)] for i, (q, a) in enumerate(zip(ASK, answers), 1))))
    z = zipfile.ZipFile(io.BytesIO(d))
    return zipped({**{n: z.read(n) for n in z.namelist()}, "word/numbering.xml": NUM, "word/_rels/document.xml.rels": RELS})


class Marks(unittest.TestCase):
    def test_there_and_back(self):
        random.seed(7)
        bits = "alpha be-ta 24 hours **not (x) [y] AES-256 & <b> _ * don't É : , . - 1. 2)".split(" ")
        for _ in range(3000):
            sp = [(random.choice(["", " "]) + " ".join(random.choice(bits) for _ in range(random.randint(1, 3))) + random.choice(["", " "]), random.random() < .4, random.choice(["", "", "https://a.b/c?x=1&y=2", "mailto:a@b.co"])) for _ in range(random.randint(1, 5))]
            text, m = "".join(t for t, _, _ in sp), rich.mark(sp)
            self.assertTrue(rich.bare(m) == text or m == text, (sp, m))

    def test_what_is_no_mark(self):
        for s in ("2**3**4 is 4,096", "a ** b ** c", "**", "see [name] (later)", "[x](javascript:alert(1))", "f(x)[1](2)", "- ", "5 * 3 * 2"):
            self.assertEqual(rich.bare(s), s)
        self.assertEqual([k for k, *_ in rich.lines("1. Yes")], ["p"])
        self.assertEqual([k for k, *_ in rich.lines("2024. A good year\n-5 degrees\n--- \n3. Third\n7. Seventh")], ["p"] * 5)

    def test_lists(self):
        L = rich.lines("1. a\n   - x\n   - y\n2. b\n\n3. c\nThen\n1. d\n2. e")
        self.assertEqual([(k, at) for k, at, *_ in L], [("n", 0), ("b", 1), ("b", 1), ("n", 0), ("p", 0), ("n", 0), ("p", 0), ("n", 0), ("n", 0)])
        self.assertIs(L[0][2], L[5][2])
        self.assertIsNot(L[0][2], L[7][2])

    def test_typed_and_pasted(self):
        self.assertEqual(rich.tidy("• a\n  ▪ b\n[x](javascript:alert(1)) y"), "- a\n  - b\nx y")
        self.assertEqual(rich.flat("**a**\n- [b](https://c.d/e)\n- [https://c.d](https://c.d)\n- [x@y.co](mailto:x@y.co)"), "a\n• b (https://c.d/e)\n• https://c.d\n• x@y.co")

    def test_from_a_web_page(self):
        for h, want in {"<p>Yes, <b>all</b>.</p><ol><li><p>One</p></li><li>Two<ul><li>deep</li></ul></li><li>Three</li></ol>": "Yes, **all**.\n1. One\n2. Two\n  - deep\n3. Three",
                        "<ol start='4'><li>a</li><li>b</li></ol>": "4. a\n5. b", "<p><strong>All of it is bold.</strong></p>": "All of it is bold.",
                        "<p>See <a href='https://t.co/x(1)' target=_blank>our <b>trust</b> page</a>, <a href='javascript:x()'>not this</a>.</p>": "See [our trust page](https://t.co/x%281%29), not this.",
                        "<ol><li><p>One</p><p>more</p></li><li>Two</li></ol><p>x</p>": "1. One\n  more\n2. Two\nx", "<p>un<b>bold</b>ed</p><h3>Head</h3><p>5 &lt; 6 &amp; 7</p>": "unbolded\n**Head**\n5 < 6 & 7", "<ul><li></li></ul><p>x</p>": "x",
                        "<p>99.9<sup>1</sup>% and 10<sup>3</sup></p>": "99.9¹% and 10³", "Yes.<div>Backups</div><dl><dt>a</dt><dd>b</dd></dl>": "Yes.\nBackups\na\nb", "<p>Dana <dana@x.example>, load<limit and queue>5</p>": "Dana <dana@x.example>, load<limit and queue>5",
                        "<p><![if !supportLists]><span>·<span>&nbsp; </span></span><![endif]>One<o:p></o:p></p><p>Two</p>": "- One\nTwo", "<ol type='a'><li>x</li><li>y</li></ol>": "a. x\nb. y", "<p><span style='font-weight:700'>B</span> c</p>": "**B** c",
                        "<ul><li><b>a</li><li>b</li></ul><p>c</p>": "- **a**\n- b\nc", '<p>See <a href="https://a.b/o\'k x">it [here]</a></p>': "See it [here] (https://a.b/o'k%20x)", "<font color=red>a &rsquo; b</font>": "a ’ b"}.items():
            self.assertEqual(rich.from_html(h), want)

    def test_no_check_sees_the_marks(self):
        a, b = "We keep **30 days** of [logs](https://x.y/90-days).\n- AES-**256** is on\n- **Two** copies", "We keep 30 days of logs.\n- AES-256 is on\n- Two copies"
        for f in (A.same, A.gist, A.words, A.facts, A.sentences):
            self.assertEqual(f(a.replace("AES-**256**", "**AES-256**")), f(b), f)


class Files(Case):
    qs = test_forms.Drawn.open if hasattr(test_forms, "Drawn") else None

    def setUp(self):
        super().setUp()
        got = filled([para(run("Every day.")), para(run("What is covered: ", "<w:b/>"), run("all of it.")), item("Databases", 1), item("Files", 1), item("Attachments", 1, 1), para(run("Then we test:")), item("Restore", 2), item("Compare", 2), para(run("See "), f'<w:hyperlink {R} r:id="rId7">{run("our page")}</w:hyperlink>', run("."))],
                     [para(run("Yes, all of it.", "<w:b/>"))],
                     [para(run("Yes, by ", '<w:b w:val="0"/>'), run("every manager", '<w:b/>'), run(".")), para(), para('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> HYPERLINK "https://a.b/c" </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>', run("Here"), '<w:r><w:fldChar w:fldCharType="end"/></w:r>', run(" is how."))])
        self.out = self.run_("learn", self.temp("old.docx", got), "--customer", "Harbor Bank", "--on", "2026-12-01")
        self.got = {x["q"]: x["a"] for x in self.book().live()}

    def into(self, data, name, *more, ext="docx"):
        self.run_("open", self.temp(f"{name}.{ext}", data), "--customer", name)
        self.run_("fill", name.lower(), "--same")
        out = os.path.join(self.t, f"{name}-out DRAFT.{ext}")
        self.assertIn("read back and matching", self.run_("export", name.lower(), "--draft", "--out", out))
        return out

    def test_learned_from_word(self):
        self.assertEqual(self.got[ASK[0]], "Every day.\n**What is covered:** all of it.\n- Databases\n- Files\n  - Attachments\nThen we test:\n1) Restore\n2) Compare\nSee [our page](https://trust.lumen.example/a?b=1&c=%282%29).")
        self.assertEqual(self.got[ASK[1]], "Yes, all of it.")
        self.assertEqual(self.got[ASK[2]], "Yes, by **every manager**.\n\n[Here](https://a.b/c) is how.")

    def test_into_every_kind_of_word_form_and_out_again(self):
        forms = {"Tab": docx(table(["No.", "Question", "Response"], *([str(i), q, ""] for i, q in enumerate(ASK, 1)))), "Under": docx(*(x for q in ASK for x in (p(q), p("Response:"), p()))),
                 "Cell": docx(table(*([[p(q), p("Response:")]] for q in ASK))), "Plain": docx(*(x for q in ASK for x in (p(q, "H2"), p())))}
        z = zipfile.ZipFile(io.BytesIO(forms["Tab"]))
        forms["Lists"] = zipped({**{n: z.read(n) for n in z.namelist()}, "word/numbering.xml": NUM, "word/_rels/document.xml.rels": RELS.replace("rId7", "vanwinklex1").replace("</Rel", '<Relationship Id="n" Type="x/numbering" Target="numbering.xml"/></Rel')})
        for n, data in forms.items():
            out = self.into(data, n)
            z = zipfile.ZipFile(out)
            for x in z.namelist():
                minidom.parseString(z.read(x))
            d = z.read("word/document.xml").decode()
            ids = {m for m in re.findall(r'vwr:id="([^"]+)"', d)}
            self.assertEqual(len(set(re.findall(r'Id="([^"]+)"', z.read("word/_rels/document.xml.rels").decode()))), len(re.findall(r'\bId="', z.read("word/_rels/document.xml.rels").decode())), n)
            self.assertTrue(ids and all(f'Id="{i}"' in z.read("word/_rels/document.xml.rels").decode() for i in ids))
            nums = z.read("word/numbering.xml").decode()
            self.assertTrue(set(re.findall(r'<w:numId w:val="(9\d+)"', d)) == set(re.findall(r'<w:num w:numId="(9\d+)"', nums)) != set(), n)
            self.assertIsNone(re.search(r"</w:num>.*<w:abstractNum ", nums), n)
            self.assertNotRegex(re.sub(r"<[^>]+>", "", d), r"\*\*|\]\(")
            f = files.read(out)  # and once more over our own file
            again = f.write({("Table 1", 2, 3 if n in ("Tab", "Lists") else 1): "- [x](https://x.y)\n- z"}) if f.sheets[0].name == "Table 1" else None
            if again:
                z = zipfile.ZipFile(io.BytesIO(again))
                for part, how in (("word/_rels/document.xml.rels", r'\bId="([^"]+)"'), ("word/numbering.xml", r'<w:num w:numId="(\d+)"'), ("word/numbering.xml", r'<w:abstractNum w:abstractNumId="(\d+)"')):
                    L = re.findall(how, z.read(part).decode())
                    self.assertEqual(len(set(L)), len(L), (n, part))
            self.run_("learn", out, "--customer", n + " Again", "--on", "2026-12-02")
            self.assertEqual({x["q"]: x["a"] for x in self.book().live() if x["q"] in self.got}, self.got, n)

    def test_the_place_keeps_its_look_and_only_its_first_line_its_number(self):
        f = docx(table(["Question", "Response"], [ASK[0], ['<w:p><w:pPr><w:pageBreakBefore/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr><w:jc w:val="right"/></w:pPr>' + run("", '<w:sz w:val="31"/>') + "</w:p>"]], [ASK[1], ""], [ASK[2], ""]))
        d = files.Word(f)
        x = zipfile.ZipFile(io.BytesIO(d.write({("Table 1", 2, 2): "One.\nTwo **b**.\n- c"}))).read("word/document.xml").decode()
        P = re.findall(r"<w:p>.*?</w:p>", x[x.index(ASK[0]):])[:3]
        self.assertTrue(all('<w:jc w:val="right"/>' in y and '<w:sz w:val="31"/>' in y for y in P))
        self.assertEqual([y.count("pageBreakBefore") for y in P], [1, 0, 0])
        self.assertEqual([re.search(r'numId w:val="(\d+)"', y) and re.search(r'numId w:val="(\d+)"', y)[1] for y in P], ["1", "0", "9000"])
        self.assertIn('<w:rPr><w:b/><w:sz w:val="31"/></w:rPr>', P[1])

    def test_into_excel_and_csv(self):
        out = self.into(xlsx(([["Question", "Response"]] + [[q, None] for q in ASK], "")), "Sheet", ext="xlsx")
        s = files.read(out).sheets[0]
        self.assertEqual(s.get(2, 2), "Every day.\nWhat is covered: all of it.\n• Databases\n• Files\n  • Attachments\nThen we test:\n1) Restore\n2) Compare\nSee our page (https://trust.lumen.example/a?b=1&c=%282%29).")
        self.run_("learn", out, "--customer", "Sheet Two", "--on", "2026-11-01")
        out = self.into("Question,Response\n" + "\n".join(q + "," for q in ASK), "Comma", ext="csv")
        self.assertIn("• Databases", files.read(out).sheets[0].get(2, 2))

    def test_a_file_from_nothing(self):
        self.run_("open", self.temp("l.json", json.dumps([{"q": q} for q in ASK])), "--customer", "Zed")
        self.run_("fill", "zed", "--same")
        out = os.path.join(self.t, "z DRAFT.docx")
        self.run_("export", "zed", "--draft", "--out", out)
        self.run_("learn", out, "--customer", "Zed Two", "--on", "2026-12-02")
        self.assertEqual({x["q"]: x["a"] for x in self.book().live()}, self.got)

    def test_checks(self):
        self.run_("open", self.temp("c.json", json.dumps([{"q": ASK[0]}, {"q": ASK[1], "limit": [15, "char"]}])), "--customer", "Zed")
        i = {x["q"]: x["id"] for x in self.book().live()}
        say = lambda a, n=1, ok=True, src=None: self.fill("zed", {"n": n, "answer": a, "from": [src or i[ASK[n - 1]]]}, ok=ok)
        self.assertIn("leads to https://evil.example", say("See [our page](https://evil.example).", ok=False))
        self.assertIn("not in", say("Every **9 days**.", ok=False))
        self.assertIn("blank to fill in", say("See [our page].", ok=False))
        say("**Yes**, all of it", 2)
        self.assertIn("the limit is 15", say("**Yes**, all of it all", 2, ok=False))
        self.run_("config", "customers", '{"Northgate Bank": []}')
        self.assertIn("names another customer", say("We test for **Northgate** Bank.", ok=False))

    def test_checks_that_marks_got_past(self):
        self.run_("open", self.temp("c.json", json.dumps([{"q": ASK[0]}])), "--customer", "Zed")
        self.run_("config", "customers", '{"Northgate Bank": ["Northgate", "NGB"]}')
        self.run_("config", "never", '["guarantee", "unlimited liability"]')
        i = next(x["id"] for x in self.book().live() if x["q"] == ASK[0])
        for a, want in (("Kept 9 days, see [our page](https://evil.example/x).", "not in"), ("See https://evil.example/x.", "leads to"), ("See www.evil.example.", "leads to"), ("We test for North**gate** Bank.", "names another customer"), ("We guar**antee** it.", "never-say"),
                        ("With un**limited** liability.", "never-say"), ("With unlimited\nliability.", "never-say"), ("It is [read only].", "round brackets")):
            self.assertIn(want, self.fill("zed", {"n": 1, "answer": a, "from": [i]}, ok=False), a)
        j = next(x["id"] for x in self.book().live() if x["q"] == ASK[2])
        for a, want in (("[trust.lumen.example](https://a.b/c) has it.", "leads to another"), ("It is ti**me**ly.", "stars")):
            self.fill("zed", {"n": 1, "answer": a, "from": [i, j]})
            self.assertIn(want, self.run_("status", "zed"))
        self.assertNotIn("blank", self.fill("zed", {"n": 1, "answer": "Every day, see note [1] and [our page](https://trust.lumen.example/a?b=1&c=%282%29).", "from": [i]}, ok=False))
        self.assertTrue(A.leads("https://a.b/ngb/case.pdf", "NGB") and not A.leads("https://a.b/kingbird", "NGB"))

    def test_an_answer_in_place_of_an_older_one(self):
        old = docx(*(x for q in ASK for x in (p(q), para(run("Response: ", "<w:b/>"), run("We used to do this.")), p("And that."), p())), p("Signed: ______ Date: ______"))
        self.run_("open", self.temp("o.docx", old), "--customer", "Zed", "--over")
        self.run_("fill", "zed", "--same")
        out = os.path.join(self.t, "o DRAFT.docx")
        self.assertIn("read back and matching", self.run_("export", "zed", "--draft", "--out", out))
        text = "\n".join(t for _, t, _ in files.read(out).paras)
        self.assertNotRegex(text, "used to|And that")
        self.assertEqual((text.count("Response: "), text.count("Every day."), text.count("Signed: ______")), (3, 1, 1))

    def test_a_signature_line_is_no_answer(self):
        f = docx(*(x for q in ASK for x in (p(q), p("Yes, we do."))), p("Signed: ______ Date: ______"))
        self.run_("learn", self.temp("s.docx", f), "--customer", "Zed", "--on", "2026-12-03")
        self.assertEqual({x["a"] for x in self.book().live()}, {"Yes, we do."})

    def test_lists_that_count_in_letters_or_go_on(self):
        for a in ("Then:\na) one\nb) two\n  1. deep\n  2. deeper\nc) three", "4. four\n5. five", "- a\n  - b\n    - c\n      - d\n- e", "- one\n  goes on\n- two", "1. a\n  1. alone\n2. b"):
            f = files.Word(docx(table(["Question", "Response"], *([q, ""] for q in ASK))))
            n = files.Word(f.write({("Table 1", 2, 2): a}))
            s = n.sheets[0]
            self.assertEqual(n.looks(s, (2, 2), s.get(2, 2)), a)
        for a in ("- 20 °C to + 40 °C", "i. e. not this", "A. Smith signs it."):
            self.assertEqual([k for k, *_ in rich.lines(a)], ["p"])
            self.assertEqual(rich.flat(a), a)
        self.assertEqual(rich.tidy("* a\n* b"), "- a\n- b")
        self.assertEqual(rich.tidy("* only a footnote"), "* only a footnote")

    def test_lists_as_libreoffice_saves_them(self):
        nums = NUM.replace('</w:numbering>', '<w:num w:numId="5"><w:abstractNumId w:val="4"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num><w:num w:numId="6"><w:abstractNumId w:val="4"/></w:num><w:num w:numId="7"><w:abstractNumId w:val="4"/></w:num></w:numbering>')
        d = zipfile.ZipFile(io.BytesIO(docx(table(["Question", "Response"], [ASK[0], [item("a", 5), item("b", 6), item("c", 7)]], [ASK[1], ""], [ASK[2], ""]))))
        f = files.Word(zipped({**{n: d.read(n) for n in d.namelist()}, "word/numbering.xml": nums}))
        self.assertEqual(f.looks(f.sheets[0], (2, 2), "a\nb\nc"), "1) a\n2) b\n3) c")

    def test_what_a_colleague_changed_keeps_the_rest(self):
        old = "**Note:** see [our page](https://a.b/c).\n- one\n- two **bold words** here"
        self.assertEqual(rich.regain(rich.flat(old), old), old)
        self.assertEqual(rich.regain(rich.flat(old).replace("one", "one and a half").replace("here", "there") + "\nMore.", old), old.replace("one", "one and a half").replace("here", "there") + "\nMore.")

    def test_out_as_csv_and_back(self):
        self.run_("add", "--q", "Which reports do you have?", "--a", "- SOC 2\n- ISO 27001", "--by", "Sam Ortiz")
        was = {x["q"]: x["a"] for x in self.book().live()}
        out = os.path.join(self.t, "l.csv")
        self.run_("export-library", "--out", out)
        self.d = os.path.join(self.t, "second")
        self.run_("init", "--name", "Lumen")
        self.run_("import", out, "--from", "the first")
        self.assertEqual({x["q"]: x["a"] for x in self.book().live()}, was)

    def test_a_link_with_a_customer_in_it_is_theirs(self):
        self.run_("config", "customers", '{"Northgate Bank": ["Northgate"]}')
        f = docx(table(["Question", "Response"], ["Where is your trust page?", [para(run("For Northgate "), run("Bank", "<w:b/>"), run(": "), f'<w:hyperlink {R} r:id="rId7">{run("this page")}</w:hyperlink>')]], ["Do you train staff?", "Yes."], ["Do you log access?", "Yes."]))
        z = zipfile.ZipFile(io.BytesIO(f))
        self.run_("learn", self.temp("n.docx", zipped({**{n: z.read(n) for n in z.namelist()}, "word/_rels/document.xml.rels": RELS.replace("trust.lumen", "north-gate.lumen")})), "--customer", "Northgate Bank", "--on", "2026-12-01")
        a = next(x["a"] for x in self.book().live() if "trust page" in x["q"])
        self.assertEqual(a, "For {customer}: this page")

    def test_a_colleague_sees_words_not_marks(self):
        self.run_("open", self.temp("c.json", json.dumps([{"q": q} for q in ASK])), "--customer", "Zed")
        self.run_("fill", "zed", "--same")
        out = os.path.join(self.t, "r.xlsx")
        self.run_("sheet", "zed", "Sam Ortiz", "--review", "--out", out)
        f = files.read(out)
        self.assertNotRegex(" ".join(f.sheets[0].cells.values()), r"\*\*|\]\(")
        back = self.temp("b.xlsx", f.write({("Review", 5, 7): "Yes", ("Review", 6, 7): "Changed", ("Review", 6, 8): "• All of it\n• Backups too", ("Review", 7, 7): "Yes"}))
        self.run_("back", "zed", back, "--by", "Sam Ortiz")
        J = A.job(self.book(), "zed")[1]["questions"]
        self.assertEqual([q["state"] for q in J][::2], ["approved"] * 2)
        self.assertIn("**What is covered:**", J[0]["answer"])
        self.assertIn("- All of it\n- Backups too", json.dumps(J[1]).replace("\\n", "\n"))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_page_shows_them(self):
        with open(os.path.join(os.path.dirname(files.__file__), "page.py"), encoding="utf-8") as f:
            line = re.search(r"const M=.*", f.read())[0]
        js = "const E=s=>String(s).replace(/[&<>\"']/g,c=>'&#'+c.charCodeAt()+';');" + line + "process.stdout.write(M(E(process.argv[1])))"
        r = subprocess.run(["node", "-e", js, "**a** **b** <i>\n- [c](https://d.e/?f=1&g=\"x) 2**3**4\n- [ok](https://d.e/?f=1&g=2) [no](javascript:x)"], stdout=subprocess.PIPE, timeout=30)
        self.assertEqual(r.stdout.decode(), '<b>a</b> <b>b</b> &#60;i&#62;\n• [c](https://d.e/?f=1&#38;g=&#34;x) 2**3**4\n• <a href="https://d.e/?f=1&#38;g=2" target="_blank" rel="noopener noreferrer">ok</a> [no](javascript:x)'.replace("[c](https://d.e/?f=1&#38;g=&#34;x)", '<a href="https://d.e/?f=1&#38;g=&#34;x" target="_blank" rel="noopener noreferrer">c</a>'))
