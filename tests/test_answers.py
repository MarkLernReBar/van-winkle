"""python3 -m unittest discover -s tests"""
import contextlib, io, json, os, re, shutil, sys, tempfile, unittest, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "scripts"))
os.environ["ANSWERS_TODAY"] = "2026-12-23"
import answers as A
import files

F = lambda n: os.path.join(HERE, "files", n)


class Case(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, True)
        self.d = os.path.join(self.t, "answers")
        self.run_("init", "--name", "Tidewell")

    def run_(self, *a, ok=True, stdin=None):
        o = io.StringIO()
        old = sys.stdin
        sys.stdin = io.StringIO(stdin or "")
        try:
            with contextlib.redirect_stdout(o), contextlib.redirect_stderr(o):
                r = A.main(["--dir", self.d, *map(str, a)])
        finally:
            sys.stdin = old
        self.assertEqual(r == 0, ok, o.getvalue())
        return o.getvalue()

    def fill(self, job, *drafts, ok=True):
        return self.run_("fill", job, stdin=json.dumps(drafts), ok=ok)

    def book(self):
        return A.Book(self.d)

    def job(self, name):
        return {q["n"]: q for q in A.job(self.book(), name)[1]["questions"]}

    def past(self):
        self.run_("learn", F("past.xlsx"), "--customer", "Harborline Freight Lines", "--alias", "Harbor", "--on", "2026-08-10")

    def policy(self):
        p = os.path.join(self.t, "p.txt")
        with open(p, "w") as f:
            f.write("Incident policy\n\nCustomers are notified of a confirmed breach within 72 hours.")
        self.run_("doc", p, "--title", "Incident policy", "--on", "2026-05-01")

    def temp(self, name, data):
        p = os.path.join(self.t, name)
        with open(p, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode())
        return p


class Library(Case):
    def test_learn_takes_out_the_customer(self):
        self.past()
        L = self.book().live()
        self.assertEqual(len(L), 10)
        self.assertNotIn("Harbor", json.dumps([x["a"] for x in L]))
        self.assertTrue(any("{customer}'s data" in x["a"] for x in L))

    def test_learning_twice_adds_nothing(self):
        self.past()
        self.past()
        self.assertEqual(len(self.book().items), 10)

    def test_newer_wins_older_does_not(self):
        self.run_("add", "--q", "What is your uptime?", "--a", "99.9%", "--by", "Sam", "--on", "2026-05-01")
        self.run_("add", "--q", "What is your uptime?", "--a", "99.5%", "--by", "Sam", "--on", "2025-05-01", ok=False)
        self.run_("add", "--q", "1.2) What is your uptime", "--a", "99.95%", "--by", "Sam")
        self.assertEqual([x["a"] for x in self.book().live()], ["99.95%"])
        self.assertIn("99.9%", self.run_("history", "A1"))

    def test_a_person_has_to_vouch(self):
        self.run_("add", "--q", "q one two", "--a", "yes", ok=False)
        self.run_("add", "--q", "q one two", "--a", "yes", "--by", "Sam")
        self.run_("fresh", "A1", ok=False)
        self.run_("retire", "A1", ok=False)

    def test_age_and_expiry(self):
        self.run_("add", "--q", "Old answer here?", "--a", "Yes", "--by", "Sam", "--on", "2025-10-01")
        self.run_("add", "--q", "Certificate valid?", "--a", "Yes", "--by", "Sam", "--until", "2026-12-01")
        self.assertIn("2 out of date", self.run_("upkeep"))

    def test_disagreements(self):
        self.run_("add", "--q", "What is your recovery time objective?", "--a", "4 hours", "--by", "Sam")
        self.run_("add", "--q", "What is the recovery time objective (RTO)?", "--a", "8 hours", "--by", "Sam")
        self.run_("add", "--q", "Is data stored outside the US?", "--a", "No", "--by", "Sam")
        self.run_("add", "--q", "Is data stored inside the US?", "--a", "Yes", "--by", "Sam")
        self.assertEqual(len(self.book().clashes()), 1)

    def test_find_by_other_words(self):
        self.past()
        b = self.book()
        for q, want in (("Is 2FA mandatory for staff?", "multi-factor"), ("Do you allow SAML login?", "single sign-on"), ("RTO and RPO / recovery objectives", "recovery time"), ("pentest cadence", "penetration")):
            hits = b.find(q)
            self.assertTrue(hits and want in b.items[hits[0][0]]["q"].lower(), q)

    def test_no_words_in_common_shows_the_list(self):
        self.run_("add", "--q", "How many employees do you have?", "--a", "85", "--by", "Sam")
        p = self.temp("q.json", json.dumps([{"q": "Outline the total workforce count."}]))
        self.run_("open", p, "--customer", "Zed")
        t = self.run_("next", "zed")
        self.assertIn("NO GOOD MATCH", t)
        self.assertIn("A1 How many employees", t)

    def test_damaged_library_is_reported(self):
        self.past()
        with open(os.path.join(self.d, "library.jsonl"), "a") as f:
            f.write("{broken\n")
        self.assertIn("damaged", self.run_("upkeep", ok=False))


class Checks(Case):
    def setUp(self):
        super().setUp()
        self.past()
        self.policy()
        self.run_("open", F("new.xlsx"), "--customer", "Meridian Health Partners", "--due", "2027-01-08")
        self.of = {q["id"]: n for n, q in self.job("meridian").items()}

    def refuse(self, id, why, **d):
        self.assertIn(why, self.fill("meridian", dict(d, n=self.of[id]), ok=False))
        self.assertEqual(self.job("meridian")[self.of[id]]["state"], "open")

    def test_questions_found(self):
        self.assertEqual(len(self.of), 11)
        q = self.job("meridian")[self.of["2.4"]]
        self.assertEqual((q["options"], q["limit"], q["section"]), (["Yes", "No", "Partial", "N/A"], [200, "char"], "Data"))

    def test_a_pick_only_where_it_makes_sense(self):
        mild = {"options": ["Yes", "No", "Partial", "N/A"], "choice": [1, 3], "text": [1, 4]}
        for s in ("What is your total headcount?", "Describe how access is revoked.", "In which country is it hosted?", "Following an outage, how long until it is back?", "List your subprocessors", "Once we cancel, when is data destroyed?", "Please list who has access"):
            self.assertTrue(A.no_pick(dict(mild, q=s)), s)
        for s in ("Do you know who has access?", "When staff leave, is access removed?", "Data is encrypted.", "Is there a plan, and what is it?", "What is your policy? Is it reviewed?", "The vendor shall state how it backs up"):
            self.assertFalse(A.no_pick(dict(mild, q=s)), s)
        self.assertFalse(A.no_pick(dict(mild, q="What is your tier?", options=["Gold", "Silver"])))
        self.assertFalse(A.no_pick({"q": "What is it?", "options": ["Yes", "No"], "choice": [1, 3]}))

    def test_part_known_part_asked(self):
        n = self.of["2.4"]
        self.fill("meridian", {"n": n, "pick": "Partial", "answer": self.book().items["A7"]["a"], "from": ["A7"], "ask": "Priya Nair", "why": "Who confirms it?"})
        self.assertEqual(self.job("meridian")[n]["state"], "check")
        self.assertIn("WAITING FOR Priya Nair", self.run_("status", "meridian"))
        p = os.path.join(self.t, "s.xlsx")
        self.run_("sheet", "meridian", "Priya Nair", "--out", p)
        f = files.read(p)
        self.assertIn("Please confirm or add: Who confirms it?", f.sheets[0].get(5, 3))
        s = f.sheets[0].name
        with open(p, "wb") as o:
            o.write(f.write({(s, 5, 4): "Yes", (s, 5, 5): "Data is deleted and Priya's team confirms it in writing."}))
        self.run_("back", "meridian", p, "--by", "Priya Nair")
        q = self.job("meridian")[n]
        self.assertEqual((q["pick"], q["state"], q.get("who"), q["reply"]["pick"]), ("Partial", "check", None, "Yes"))  # both kept, until someone makes one answer of them
        self.assertNotIn("WAITING", self.run_("status", "meridian"))

    def test_matched_by_meaning_is_shown_not_flagged(self):
        n = self.of["1.1"]
        x = self.book().items["A4"]
        self.fill("meridian", {"n": n, "pick": "Yes", "answer": x["a"], "from": ["A4"]})
        self.assertEqual(self.job("meridian")[n]["state"], "draft")
        t = self.run_("status", "meridian")
        self.assertIn("MATCHED BY MEANING", t)
        self.assertIn(x["q"][:30], t)
        self.assertIn(f"not approved: {n}.", self.run_("approve", "meridian", "--clean", "--by", "Sam"))
        self.assertEqual(self.job("meridian")[n]["state"], "draft")

    def test_the_heading_names_the_picks(self):
        self.assertEqual(A.heading_picks("Response (Yes / No / Partial)"), ["Yes", "No", "Partial"])
        self.assertEqual(A.heading_picks("Yes/No/N/A"), ["Yes", "No", "N/A"])
        self.assertEqual(A.heading_picks("Answer"), [])
        p = os.path.join(self.t, "h.csv")
        with open(p, "w") as f:
            f.write("Ref,Question,Yes / No / Partial,Comments\n" + "".join(f"B{i},{q},,\n" for i, q in enumerate(["When was the company founded?", "Do you review access monthly?", "Is data encrypted?", "Do you have an office in Zed County?"], 1)) + "Comments may not exceed 300 characters,,,\n")
        self.assertIn("300 char", self.run_("open", p, "--customer", "Zed County", "--name", "z", "--look"))
        self.run_("open", p, "--customer", "Zed County", "--name", "z", "--limit", "300 char")
        J = self.job("z")
        self.assertEqual((J[2]["hint"], J[2]["limit"]), (["Yes", "No", "Partial"], [300, "char"]))
        t = self.run_("next", "z")
        self.assertIn("Yes / No / Partial, or leave it out", t)
        self.run_("fill", "z", stdin=json.dumps([{"n": 2, "pick": "No", "answer": "Access is reviewed every quarter, not monthly.", "from": ["A3"]}, {"n": 4, "ask": "Luis", "why": "Is there an office in Zed County, or one Harbor uses?"}]))
        self.assertIn("monthly", self.run_("fill", "z", stdin=json.dumps([{"n": 2, "pick": "Yes", "answer": "Access is reviewed monthly.", "from": ["A3"]}]), ok=False))
        q = os.path.join(self.t, "l.xlsx")
        self.run_("sheet", "z", "Luis", "--out", q)
        s = files.read(q).sheets[0]
        self.assertEqual(s.get(5, 3), "Is there an office in Zed County, or one another customer uses?")
        self.assertEqual(s.options(5, 4), ["Yes", "No", "Partial"])

    def test_month_alone(self):
        self.assertEqual(A.day("2026-06"), "2026-06-01")

    def test_same_words_only(self):
        self.run_("fill", "meridian", "--same")
        got = [q["id"] for q in self.job("meridian").values() if q["state"] == "draft"]
        self.assertEqual(got, ["1.1", "2.1", "3.4"])

    def test_same_leaves_out_of_date_alone(self):
        os.environ["ANSWERS_TODAY"] = "2027-12-23"
        self.addCleanup(os.environ.__setitem__, "ANSWERS_TODAY", "2026-12-23")
        self.assertIn("0 questions", self.run_("fill", "meridian", "--same"))

    def test_refusals(self):
        self.refuse("3.3", "24 hour", pick="Yes", answer="We will notify you within 24 hours.", **{"from": ["D1:2"]})
        self.refuse("1.3", "every month", pick="Yes", answer="Reviewed every month by system owners.", **{"from": ["A3"]})
        self.refuse("3.2", "SOC", pick="Yes", answer="We hold a current SOC 2 Type II report.", **{"from": ["A5"]})
        self.refuse("2.1", "one of", pick="Sure", answer="Encrypted with AES-256.", **{"from": ["A4"]})
        self.refuse("2.4", "limit is 200", pick="Yes", answer="Data is deleted. " * 20, **{"from": ["A7"]})
        self.refuse("2.4", "another customer", pick="Yes", answer="As for Harbor, data is deleted.", **{"from": ["A7"]})
        self.refuse("2.4", "no source", pick="Yes", answer="Data is deleted.")
        self.refuse("2.4", "no source A99", pick="Yes", answer="Data is deleted.", **{"from": ["A99"]})
        self.refuse("2.4", "blank", pick="Yes", answer="Data is deleted in [period].", **{"from": ["A7"]})

    def test_flags(self):
        self.fill("meridian", {"n": self.of["2.1"], "pick": "No", "answer": "Customer data is not encrypted.", "from": ["A4"]}, {"n": self.of["3.1"], "pick": "Yes", "answer": "Yes.", "from": ["A3"]})
        J = self.job("meridian")
        self.assertIn("said yes", J[self.of["2.1"]]["flags"][0])
        self.assertTrue(J[self.of["3.1"]]["far"])
        self.assertNotIn("flags", J[self.of["3.1"]])

    def test_wording_of_facts(self):
        ok = [("99.90% uptime", "uptime of 99.9%"), ("4 hours", "four hours"), ("30-day", "30 days"), ("quarterly", "every quarter"), ("$5M", "$5M of cover"), ("TLS 1.2", "TLS 1.2+"), ("24/7", "24x7"), ("5,000 people", "5000 people")]
        for a, s in ok:
            self.assertEqual(A.unproven(a, [s]), [], (a, s))
        for a, s in [("4 hours", "4 days"), ("TLS 1.3", "TLS 1.2"), ("ISO 27001", "ISO 27701"), ("March 2026", "April 2026"), ("$50,000", "$5,000"), ("FedRAMP", "HIPAA")]:
            self.assertTrue(A.unproven(a, [s]), (a, s))

    def test_approval_and_export(self):
        self.run_("fill", "meridian", "--same")
        n = self.of["3.3"]
        self.fill("meridian", {"n": n, "pick": "Partial", "answer": "We notify customers within 72 hours.", "from": ["D1:2"], "note": "They want 24"})
        self.run_("export", "meridian", ok=False)
        self.run_("approve", "meridian", "--clean", ok=False)
        self.run_("approve", "meridian", "--clean", "--by", "Sam")
        self.assertEqual(self.job("meridian")[n]["state"], "check")
        out = os.path.join(self.t, "out.xlsx")
        self.assertIn("LEFT BLANK", self.run_("export", "meridian", "--out", out))
        old, new = zipfile.ZipFile(F("new.xlsx")), zipfile.ZipFile(out)
        self.assertEqual(old.namelist(), new.namelist())
        self.assertEqual(sum(old.read(i) != new.read(i) for i in old.namelist()), 1)
        self.assertIn(b'fullCalcOnLoad="1"', new.read("xl/workbook.xml"))
        s = files.read(out).sheets[1]
        self.assertEqual((s.get(6, 3), s.get(17, 3)), ("Yes", ""))
        self.assertIn((6, 6), s.formulas)
        self.assertIn("used again", self.run_("keep", "meridian"))

    def test_page(self):
        self.fill("meridian", {"n": self.of["3.1"], "ask": "Priya </script>", "why": "?"})
        self.run_("view", "meridian")
        with open(os.path.join(A.job(self.book(), "meridian")[0], "answers.html"), encoding="utf-8") as f:
            h = f.read()
        self.assertEqual(h.count("</script>"), 1)
        self.assertIsNone(re.search(r"""(src|href)=["']?https?:""", h))


class People(Case):
    def setUp(self):
        super().setUp()
        self.past()
        self.run_("open", F("new.xlsx"), "--customer", "Meridian Health Partners")
        self.fill("meridian", {"n": 8, "ask": "Priya Nair", "why": "Harbor asked too"}, {"n": 9, "ask": "Priya Nair", "why": ""}, {"n": 10, "ask": "Priya Nair", "why": ""})
        self.p = os.path.join(self.t, "s.xlsx")

    def write(self, src, cells):
        f = files.read(src)
        with open(src, "wb") as h:
            h.write(f.write({(f.sheets[0].name, r, c): v for (r, c), v in cells.items()}))

    def test_a_colleague_answers(self):
        self.run_("sheet", "meridian", "priya nair", "--by-day", "+1w", "--out", self.p)
        s = files.read(self.p).sheets[0]
        self.assertEqual(s.options(5, 4), ["Yes", "No", "Partial", "N/A"])
        self.assertNotIn("Harbor", json.dumps(list(s.cells.values())))
        self.write(self.p, {(5, 4): "No", (5, 5): "We aren't HITRUST certified. We hold SOC 2 Type II.", (6, 4): "Yes", (6, 5): "Our report covers October 2025 to September 2026.", (6, 6): "2027-09-30", (7, 5): "Don't know, ask Dana"})
        t = self.run_("back", "meridian", self.p, "--by", "Priya Nair")
        self.assertIn("2 answers", t)
        self.assertIn("ask Dana", t)
        J = self.job("meridian")
        self.assertEqual([J[n]["state"] for n in (8, 9, 10)], ["draft", "draft", "ask"])
        x = self.book().items[J[9]["from"][0]]
        self.assertEqual((x["by"], x["until"]), ("Priya Nair", "2027-09-30"))
        self.assertIn("isn't waiting", self.run_("back", "meridian", self.p, "--by", "Priya Nair"))

    def test_what_a_colleague_gets_wrong(self):
        self.run_("sheet", "meridian", "Priya Nair", "--out", self.p)
        self.write(self.p, {(5, 4): "Maybe", (5, 5): "Soon.", (6, 4): "Yes", (6, 5): "We do it for Harbor every day.", (7, 2): "Another question?", (7, 5): "Yes"})
        n = len(self.book().items)
        t = self.run_("back", "meridian", self.p, "--by", "Priya Nair", ok=False)
        for w in ("has to be one of", "names another customer", "can't be matched"):
            self.assertIn(w, t)
        self.assertEqual(len(self.book().items), n)
        self.run_("open", F("new.xlsx"), "--customer", "Zed")
        self.assertIn("another questionnaire", self.run_("back", "zed", self.p, "--by", "P", ok=False))
        self.assertIn("isn't a sheet", self.run_("back", "zed", F("past.xlsx"), "--by", "P", ok=False))

    def test_review(self):
        self.run_("fill", "meridian", "--same")
        self.run_("sheet", "meridian", "Sam", "--review", "--out", self.p)
        self.fill("meridian", {"n": 11, "pick": "Yes", "answer": "An independent firm tests the product.", "from": ["A9"]})
        self.write(self.p, {(5, 7): "Yes", (6, 7): "Changed", (6, 8): "Encrypted at rest with AES-256.", (7, 7): "Yes"})
        t = self.run_("back", "meridian", self.p, "--by", "Sam", ok=False)
        self.assertIn("has changed since", t)
        J = self.job("meridian")
        self.assertEqual([J[n]["state"] for n in (1, 4, 11)], ["approved", "approved", "draft"])
        self.assertEqual(J[4]["answer"], "Encrypted at rest with AES-256.")


class Files(Case):
    def test_word(self):
        self.past()
        for q, a in (("Describe your company and the customers you serve.", "We make <scheduling> software & more.\nFor field teams."), ("How long does implementation take?", "Six weeks.")):
            self.run_("add", "--q", q, "--a", a, "--by", "Sam")
        self.run_("open", F("rfp.docx"), "--customer", "City of Alder")
        self.run_("fill", "alder", "--same")
        self.run_("approve", "alder", "--clean", "--by", "Sam")
        out = os.path.join(self.t, "o.docx")
        self.run_("export", "alder", "--out", out)
        f = files.read(out)
        text = [t for _, t, _ in f.paras]
        i = next(k for k, t in enumerate(text) if t.startswith("1.1"))
        self.assertEqual(text[i + 1:i + 3], ["We make <scheduling> software & more.", "For field teams."])
        self.assertNotIn("[Enter response here]", text)
        self.assertIn("AES-256", f.sheets[0].get(2, 3))

    def test_layouts_of_common_forms(self):
        for name, want in (("hecvat", ("A", "B", "C", "D", 4)), ("caiq", ("A", "B", "C", "E", 6)), ("erp", ("A", "B", "D", "E", 3)), ("sig", ("A", "B", "C", "D", 2))):
            s, m, qs = A.survey(files.read(F(name + ".xlsx")), None)[0]
            self.assertEqual(tuple(A.letter(m[k]) for k in ("id", "q", "choice", "text")) + (len(qs),), want, name)
        self.run_("open", F("hecvat.xlsx"), "--customer", "State U")
        q = self.job("state")[1]
        self.assertEqual((q["text"], "choice" in q, q["section"]), ([6, 3], False, "Company Overview"))
        self.assertIn("Also ours to fill: D", self.run_("open", F("caiq.xlsx"), "--customer", "Q", "--name", "caiq"))
        self.run_("add", "--q", "general", "--a", "Yes, we do.", "--by", "Sam")
        d = {"n": 1, "pick": "Yes", "answer": "Yes, we do.", "from": ["A1"], "more": {"D": "Mine"}}
        self.assertIn("D has to be one of", self.fill("caiq", d, ok=False))
        self.fill("caiq", dict(d, more={"D": "CSP-owned"}))
        out = os.path.join(self.t, "c DRAFT.xlsx")
        self.run_("export", "caiq", "--draft", "--out", out)
        self.assertEqual(files.read(out).sheets[0].get(3, 4), "CSP-owned")

    def test_word_checkboxes_and_dropdowns(self):
        self.past()
        self.run_("open", F("controls.docx"), "--customer", "Zed")
        J = self.job("zed")
        self.assertEqual([q.get("options") for q in J.values()], [["Yes", "No", "N/A"], ["Fully meets", "Does not meet"], ["Yes", "No"], None, ["Yes", "No"], ["Yes", "No"]])
        self.run_("fill", "zed", "--same")
        self.run_("approve", "zed", "--clean", "--by", "Sam")
        out = os.path.join(self.t, "o.docx")
        self.run_("export", "zed", "--out", out)
        f = files.read(out)
        t = f.sheets[0]
        self.assertEqual((" ".join(t.get(2, 2).split()), t.get(3, 2)), ("☒ Yes ☐ No ☐ N/A", "Fully meets"))
        self.assertIn("AES-256", t.get(2, 3))
        self.assertEqual(f.data.count(b'w14:checked w14:val="1"'), 2)
        self.assertNotIn(b"showingPlcHdr", f.data)
        self.assertEqual(f.data.count(b"<w:checked/>"), 1)
        text = [" ".join(x.split()) for _, x, _ in f.paras]
        self.assertIn("Is customer data encrypted in transit? ☒ Yes ☐ No", text)
        i = text.index("☒ Yes ☐ No")
        self.assertIn("$5,000,000", text[i + 1])

    def test_forms_built_on_lookups(self):
        """The real HECVAT shows its questions with formulas, starts with a block of plain fields, and may be saved without results."""
        self.run_("learn", F("lookup.xlsx"), "--customer", "State U", "--on", "2026-06-01")
        L = {x["q"]: x for x in self.book().live()}
        self.assertEqual(sorted(L), ["Do you have a SOC 2 report?", "Do you have a privacy notice?", "Is there a disaster recovery plan?", "Solution provider name"])
        self.assertEqual((L["Solution provider name"]["a"], L["Solution provider name"]["pick"]), ("Tidewell Inc", ""))
        self.assertEqual(L["Do you have a privacy notice?"]["a"], "The institution hosts it.")
        t = self.run_("open", F("lookup.xlsx"), "--customer", "Zed", "--over")
        self.assertIn("own formulas", t)
        self.assertIn("customer's own use", t)
        self.run_("fill", "zed", "--same")
        out = os.path.join(self.t, "o DRAFT.xlsx")
        self.assertIn("read back and matching", self.run_("export", "zed", "--draft", "--out", out))
        self.assertEqual(files.read(out).sheets[0].get(3, 3), "Tidewell Inc")

    def test_scores_are_worked_out_again(self):
        z = zipfile.ZipFile(F("new.xlsx"))
        for swap in (b"", b'<calcPr calcId="191029"/>'):
            o = io.BytesIO()
            with zipfile.ZipFile(o, "w") as n:
                for i in z.namelist():
                    n.writestr(i, re.sub(rb"<calcPr[^>]*/>", swap, z.read(i)) if i == "xl/workbook.xml" else z.read(i))
            f = files.Excel(o.getvalue())
            x = zipfile.ZipFile(io.BytesIO(f.write({("Assessment", 6, 3): "Yes"}))).read("xl/workbook.xml")
            self.assertEqual(x.count(b'fullCalcOnLoad="1"'), 1)
            files.tree(x)

    def test_merged_and_below(self):
        self.run_("add", "--q", "general", "--a", "Yes, we do.", "--by", "Sam")
        for n in ("merged.xlsx", "below.docx"):
            self.run_("open", F(n), "--customer", "Zed", "--name", n)
            J = self.job(n)
            self.fill(n, *[dict({"n": k, "from": ["A1"]}, **({"pick": "Yes"} if "choice" in q else {}), **({"answer": "Yes, we do."} if "text" in q else {})) for k, q in J.items() if q["state"] == "open"])
            self.run_("approve", n, "1-9", "--by", "Sam")
            self.assertIn("read back and matching", self.run_("export", n))

    def test_csv(self):
        self.run_("add", "--q", "Where is data stored?", "--a", "=Dallas; \"Texas\"", "--by", "Sam")
        p = self.temp("q.csv", "Nr;Question;Answer\n1;Where is data stored?;\n2;Où est-ce – ici?;\n".encode("cp1252"))
        self.run_("open", p, "--customer", "Zed")
        self.run_("fill", "zed", "--same")
        self.run_("approve", "zed", "--clean", "--by", "Sam")
        out = os.path.join(self.t, "o.csv")
        self.run_("export", "zed", "--out", out)
        with open(out, encoding="utf-8-sig") as f:
            t = f.read()
        self.assertIn("'=Dallas", t)
        self.assertIn("Où est-ce – ici?", t)

    def test_list_from_a_portal(self):
        self.run_("add", "--q", "Where is data stored?", "--a", "In Dallas.", "--by", "Sam")
        p = self.temp("q.json", json.dumps([{"q": "Where is data stored?", "section": "Data", "id": "1"}, {"q": "Do you have a dog?", "options": ["Yes", "No"]}]))
        self.run_("open", p, "--customer", "Zed")
        self.run_("fill", "zed", "--same")
        self.run_("approve", "zed", "--clean", "--by", "Sam")
        self.run_("export", "zed", "--out", os.path.join(self.t, "o.docx"))
        self.assertIn("In Dallas.", [t for _, t, _ in files.read(os.path.join(self.t, "o.docx")).paras])

    def test_bad_files(self):
        for n, d in (("a.xlsx", b"nope"), ("b.xlsx", b"\xd0\xcf\x11\xe0x"), ("c.xls", b"x"), ("d.pdf", b"%PDF-1.4")):
            self.assertIn("Not done", self.run_("open", self.temp(n, d), "--customer", "Zed", ok=False))
        self.assertIn("Not done", self.run_("open", os.path.join(self.t, "none.xlsx"), "--customer", "Zed", ok=False))

    def test_their_original_is_safe(self):
        self.past()
        self.run_("open", F("new.xlsx"), "--customer", "Zed")
        self.run_("fill", "zed", "--same")
        src = os.path.join(self.d, "jobs", "zed-2026-12", "new.xlsx")
        self.run_("export", "zed", "--draft", "--out", src, ok=False)
        self.assertIn("Don't send", self.run_("export", "zed", "--draft"))


if __name__ == "__main__":
    unittest.main()
