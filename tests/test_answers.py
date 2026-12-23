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
        self.run_("learn", F("past.xlsx"), "--customer", "Harbor Freight Lines", "--alias", "Harbor", "--on", "2026-08-10")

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
        self.assertIn("something else", J[self.of["3.1"]]["flags"][0])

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
        s = files.read(out).sheets[1]
        self.assertEqual((s.get(6, 3), s.get(17, 3)), ("Yes", ""))
        self.assertIn((6, 6), s.formulas)
        self.assertIn("used again", self.run_("keep", "meridian"))

    def test_page(self):
        self.fill("meridian", {"n": self.of["3.1"], "ask": "Priya </script>", "why": "?"})
        self.run_("view", "meridian")
        with open(os.path.join(self.d, "answers.html"), encoding="utf-8") as f:
            h = f.read()
        self.assertEqual(h.count("</script>"), 1)
        self.assertIsNone(re.search(r"""(src|href)=["']?https?:""", h))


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
        self.assertEqual(text[i + 1], "We make <scheduling> software & more.\nFor field teams.")
        self.assertNotIn("[Enter response here]", text)
        self.assertIn("AES-256", f.sheets[0].get(2, 3))

    def test_layouts_of_common_forms(self):
        for name, want in (("hecvat", ("A", "B", "C", "D", 4)), ("caiq", ("A", "B", "C", "E", 6)), ("erp", ("A", "B", "D", "E", 3)), ("sig", ("A", "B", "C", "D", 2))):
            s, m, qs = A.survey(files.read(F(name + ".xlsx")), None)[0]
            self.assertEqual(tuple(A.letter(m[k]) for k in ("id", "q", "choice", "text")) + (len(qs),), want, name)
        self.run_("open", F("hecvat.xlsx"), "--customer", "State U")
        q = self.job("state")[1]
        self.assertEqual((q["text"], "choice" in q, q["section"]), ([6, 3], False, "Company Overview"))
        self.assertIn("Column D has a dropdown", self.run_("open", F("caiq.xlsx"), "--customer", "Q", "--look"))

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
