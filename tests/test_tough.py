"""What happens on a bad day: crashes, two people at once, damaged and hostile files, big libraries, other tools' exports."""
import glob, io, json, os, random, re, subprocess, sys, time, unittest, zipfile
from concurrent.futures import ThreadPoolExecutor

from test_answers import A, Case, F, files

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugin", "scripts", "answers.py")


class BadDays(Case):
    def alone(self, *a, stdin=""):
        return subprocess.run([sys.executable, SCRIPT, "--dir", self.d, *a], input=stdin.encode(), capture_output=True)

    def lib(self):
        return os.path.join(self.d, "library.jsonl")

    def test_two_at_once(self):
        with open(self.temp("q.json", json.dumps([{"q": f"Is thing number {i} covered?"} for i in range(16)]))) as f:
            self.run_("open", f.name, "--customer", "Meridian", "--name", "m")
        with ThreadPoolExecutor(6) as p:
            a = [p.submit(self.alone, "add", "--q", f"Is part {i} covered?", "--a", f"Yes, part {i} is covered.", "--by", "Sam") for i in range(16)]
            b = [p.submit(self.alone, "fill", "m", stdin=json.dumps([{"n": i + 1, "skip": "x"}])) for i in range(16)]
        self.assertEqual({x.result().returncode for x in a + b}, {0})
        self.assertEqual(len(self.book().live()), 16)
        self.assertEqual({q["state"] for q in self.job("m").values()}, {"skip"})

    def test_stopped_halfway(self):
        """Killed at any moment, a save is there in full or not at all."""
        self.past()
        n = len(self.book().live())
        for wait in (.1, .15, .2, .3):
            p = subprocess.Popen([sys.executable, SCRIPT, "--dir", self.d, "import", F("library backup.xlsx"), "--from", "Loopio", "--on", "2026-06"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(wait)
            p.kill()
            p.wait()
            self.assertIn(len(self.book().live()), (n, n + 3))

    def test_cut_off_line(self):
        self.past()
        n = len(self.book().live())
        with open(self.lib(), "rb") as f:
            b = f.read()
        with open(self.lib(), "wb") as f:
            f.write(b[:-9])
        self.assertIn("cut off halfway", self.run_("upkeep"))
        self.run_("add", "--q", "Do you have a cafeteria?", "--a", "No.", "--by", "Sam")
        self.assertNotIn("cut off", self.run_("upkeep"))
        self.assertIn(len(self.book().live()), (n, n + 1))

    def test_repair(self):
        self.past()
        n = len(self.book().live())
        with open(self.lib(), "rb") as f:
            b = f.read()
        with open(self.lib(), "wb") as f:
            f.write(b"\xef\xbb\xbf" + b.replace(b"\n", b"\r\n<<<<<<< theirs\r\n", 1))
        self.assertIn("repair", self.run_("list", ok=False))
        self.assertIn("<<<<<<< theirs", self.run_("repair"))
        self.run_("list", ok=False)
        self.run_("repair", "--yes")
        self.assertEqual(len(self.book().live()), n)
        self.assertTrue(os.path.exists(self.lib() + ".1.bak"))

    def test_second_copy_from_a_sync_program(self):
        self.past()
        n = len(self.book().live())
        copy = os.path.join(self.d, "library (Sam's copy).jsonl")
        with open(self.lib(), encoding="utf-8") as f, open(copy, "w", encoding="utf-8") as g:
            g.write(f.read() + json.dumps({"id": "A900", "at": "2026-12-01", "set": {"q": "Do you have a cafeteria?", "a": "No.", "source": "Sam said", "on": "2026-12-01"}}) + "\n")
        self.assertIn("second copy", self.run_("upkeep"))
        self.run_("import", copy, "--from", "the other copy")
        L = self.book().live()
        self.assertEqual((len(L), L[-1]["source"]), (n + 1, "Sam said"))

    def test_settings_are_checked(self):
        for k, v in (("review_months", "0"), ("review_months", '"12"'), ("never", "[1]"), ("people", '["Sam"]'), ("customers", '{"X": "Y"}'), ("nothing", "1")):
            self.assertIn("Not done", self.run_("config", k, v, ok=False))
        for text in ("[]", '{"name": 4}', '{"review_months": "12"}', "{"):
            with open(os.path.join(self.d, "vanwinkle.json"), "w") as f:
                f.write(text)
            self.assertIn("Not done", self.run_("list", ok=False))

    def test_one_damaged_questionnaire_leaves_the_others(self):
        self.run_("open", F("new.xlsx"), "--customer", "Meridian Health", "--name", "good")
        os.makedirs(os.path.join(self.d, "jobs", "bad"))
        with open(os.path.join(self.d, "jobs", "bad", "job.json"), "w") as f:
            f.write('{"name":')
        o = self.run_("status")
        self.assertIn("bad: can't be opened", o)
        self.assertIn("good: Meridian Health", o)

    def test_empty_and_future_answers(self):
        self.run_("add", "--q", " ", "--a", "Yes", "--by", "Sam", ok=False)
        self.run_("add", "--q", "Is it so?", "--a", " ", "--by", "Sam", ok=False)
        self.run_("add", "--q", "Is it so?", "--a", "Yes", "--by", "Sam", "--on", "2030-01-01", ok=False)
        self.run_("open", F("new.xlsx"), "--customer", " ", ok=False)
        self.assertIn("Not done", self.run_("fill", "x", stdin="[", ok=False))

    def test_forget_leaves_nothing(self):
        self.run_("open", F("new.xlsx"), "--customer", "Quillfeather Mutual", "--name", "q")
        self.run_("view", "q")
        self.run_("forget", "q", "--yes")
        left = [p for p in glob.glob(self.d + "/**/*", recursive=True) if os.path.isfile(p)]
        self.assertEqual({os.path.basename(p) for p in left}, {"vanwinkle.json"})  # its name stays there, to be kept out of other answers

    def test_no_network(self):
        for p in glob.glob(os.path.join(os.path.dirname(SCRIPT), "*.py")):
            with open(p, encoding="utf-8") as f:
                self.assertIsNone(re.search(r"^\s*(import|from)\s.*\b(socket|urllib|http|requests|ssl|ftplib|smtplib|subprocess|ctypes)\b|__import__|\beval\(|\bexec\(", f.read(), re.M), p)


class BadFiles(Case):
    def rebuilt(self, name, part, change):
        o = io.BytesIO()
        with zipfile.ZipFile(F(name)) as z, zipfile.ZipFile(o, "w") as w:
            for n in z.namelist():
                w.writestr(n, change(z.read(n)) if n == part else z.read(n))
        return self.temp("x." + name.rpartition(".")[2], o.getvalue())

    def test_doctype_anywhere(self):
        p = self.rebuilt("new.xlsx", "xl/workbook.xml", lambda d: re.sub(rb"^(<\?xml[^>]*>)?", b"<!--" + b"x" * 3000 + b'--><!DOCTYPE a [<!ENTITY b "c">]>', d, count=1))
        self.assertIn("document type", self.run_("look", p, ok=False))

    def test_other_encodings(self):
        p = self.rebuilt("rfp.docx", "word/document.xml", lambda d: re.sub(r"<\?xml[^>]*>", "", d.decode()).join(['<?xml version="1.0" encoding="UTF-16"?>', ""]).encode("utf-16"))
        self.assertEqual(files.read(p).sheets[0].cells, files.read(F("rfp.docx")).sheets[0].cells)

    def test_random_damage(self):
        """Whatever is wrong with a file, the answer is a sentence and not a crash."""
        rnd = random.Random(7)
        for n in ("new.xlsx", "controls.docx", "crosses.xlsx"):
            with open(F(n), "rb") as f:
                b = f.read()
            with zipfile.ZipFile(F(n)) as z:
                parts = [x for x in z.namelist() if x.endswith(".xml")]
            for k in range(40):
                def hurt(d):
                    i = rnd.randrange(max(len(d), 1))
                    return d[:i] + rnd.choice([b"", b"<", b"\xff", b'"-1"', b"99999999999"]) + d[i + rnd.randrange(30):]
                p = self.rebuilt(n, rnd.choice(parts), hurt) if k % 4 else self.temp("x." + n[-4:], hurt(b))
                try:
                    A.survey(files.read(p), None)
                except files.Bad:
                    pass

    def test_kinds_it_cannot_read(self):
        for n in ("a.xls", "a.ods", "a.xlsb", "a.pages", "a.xlsx", "a.csv"):
            self.assertIn("Not done", self.run_("open", self.temp(n, b"" if n in ("a.xlsx", "a.csv") else b"x"), "--customer", "Meridian", ok=False))
        self.assertIn("folder", self.run_("look", self.t, ok=False)) if os.name != "nt" else None


class Forms(Case):
    def setUp(self):
        super().setUp()
        self.run_("add", "--q", "Is customer data encrypted at rest?", "--a", "AES-256 for all of it.", "--pick", "Yes", "--by", "Sam")

    def test_a_column_for_each_answer(self):
        o = self.run_("open", F("crosses.xlsx"), "--customer", "Meridian", "--name", "m")
        self.assertIn("4 questions (number in A, question in C, pick in D, answer in G", o)
        self.assertIn("1 already filled in", o)
        self.assertEqual(self.job("m")[1]["options"], ["Yes", "No", "Not Applicable"])
        self.fill("m", {"n": 1, "pick": "Not Applicable", "answer": "AES-256.", "from": ["A1"]}, {"n": 2, "pick": "No", "answer": "No.", "from": ["A1"]}, {"n": 3, "pick": "Yes", "answer": "Yes.", "from": ["A1"]})
        self.run_("approve", "m", "1-3", "--by", "Sam")
        out = os.path.join(self.t, "out.xlsx")
        self.run_("export", "m", "--out", out)
        with zipfile.ZipFile(out) as z:
            x = z.read("xl/worksheets/sheet1.xml").decode()
        at = {m[1] for m in re.finditer(r'<c r="([A-Z]\d+)"[^>]*t="inlineStr"><is><t[^>]*>x</t>', x)}
        self.assertEqual(at, {"F3", "E4", "D5", "D6"})
        s = files.read(out).sheets[0]
        self.assertEqual([s.get(r, 4) for r in (3, 4, 5, 6)], ["Not Applicable", "No", "Yes", "Yes"])
        self.assertEqual(s.get(4, 7), "C-2: No.\nC-3: Yes.")  # one box merged over two questions

    def test_boxes_in_columns_and_plain_fields(self):
        o = self.run_("open", F("crosses.docx"), "--customer", "Meridian", "--name", "m")
        self.assertIn("Table 2: 4 questions", o)
        self.fill("m", {"n": 1, "pick": "Yes", "answer": "AES-256.", "from": ["A1"]}, {"n": 2, "pick": "No", "from": ["A1"]})
        self.run_("approve", "m", "1", "2", "--by", "Sam")
        out = os.path.join(self.t, "out.docx")
        self.run_("export", "m", "--out", out)
        with zipfile.ZipFile(out) as z:
            t = re.findall("[\u2610\u2612]", z.read("word/document.xml").decode())
        self.assertEqual("".join(t), "\u2612\u2610\u2610\u2612")

    def test_the_pick_can_wait_for_a_person(self):
        self.run_("open", F("crosses.xlsx"), "--customer", "Meridian", "--name", "m")
        self.assertIn("pick has to be", self.fill("m", {"n": 1, "answer": "AES-256.", "from": ["A1"]}, ok=False))
        self.fill("m", {"n": 1, "answer": "AES-256.", "from": ["A1"], "ask": "Lee", "why": "Is it all of it?"})
        self.assertEqual((self.job("m")[1]["state"], self.job("m")[1]["who"]), ("check", "Lee"))

    def test_the_other_way_round_gets_looked_at(self):
        self.run_("open", F("crosses.xlsx"), "--customer", "Meridian", "--name", "m")
        self.fill("m", {"n": 3, "pick": "No", "answer": "AES-256.", "from": ["A1"]}, {"n": 2, "pick": "Yes", "answer": "AES-256.", "from": ["A1"]})
        J = self.job("m")
        self.assertIn("other way round", J[3]["flags"][0])
        self.assertTrue(J[2]["far"])  # found by reading the list, so it has to be seen before it is approved

    def test_a_twin_that_disagrees_is_named(self):
        self.run_("add", "--q", "Is all customer data encrypted at rest today?", "--a", "No, not yet.", "--pick", "No", "--by", "Lee")
        self.run_("open", F("crosses.xlsx"), "--customer", "Meridian", "--name", "m")
        self.fill("m", {"n": 1, "pick": "Yes", "answer": "AES-256 for all of it.", "from": ["A1"]})
        self.assertIn("contradicted by A2", self.job("m")[1]["flags"][0])

    def test_instructions_are_not_questions(self):
        for s in ("Please complete all sections below and return to us", "Please answer all questions.", "Return the completed form by Friday"):
            self.assertFalse(files.asks(s), s)
        for s in ("Please describe your backup process", "Please provide your SOC 2 report", "Do you return all data?"):
            self.assertTrue(files.asks(s), s)

    def test_made_up_evidence_is_flagged(self):
        self.assertEqual([], A.check(self.book(), {"customer": "M", "kind": "excel"}, {"n": 1, "q": "x?", "text": [1, 1], "more": {"D": {"head": "Evidence", "options": None}}}, {"answer": "AES-256 for all of it.", "from": ["A1"], "more": {"D": "Trust page"}}, [])["flags"])
        self.assertIn("column D", A.check(self.book(), {"customer": "M", "kind": "excel"}, {"n": 1, "q": "x?", "text": [1, 1], "more": {"D": {"head": "Evidence", "options": None}}}, {"answer": "AES-256 for all of it.", "from": ["A1"], "more": {"D": "ISO 27001 certificate"}}, [])["flags"][0])


class OtherTools(Case):
    def test_loopio(self):
        self.assertIn("backup has the answers", self.run_("import", F("library report.xlsx"), "--from", "Loopio", ok=False))
        self.assertIn("4 answers have no date", self.run_("import", F("library backup.xlsx"), "--from", "Loopio", ok=False))
        o = self.run_("import", F("library backup.xlsx"), "--from", "Loopio", "--dates", F("library report.xlsx"), "--on", "2026-06")
        self.assertIn("found for 2 of 5", o)
        self.assertIn("3 new", o)
        self.assertIn("FROM THE SAME DAY", o)
        L = {x["q"]: x for x in self.book().live()}
        x = L["Is data encrypted at rest?"]
        self.assertEqual((x["a"], x["pick"], x["on"], x["until"], x["by"], x["topic"]), ("Yes, with **AES-256**.\n- Databases\n- Backups & logs", "Yes", "2026-09-01", "2027-03-01", "Priya Nair", "Security / Data / Encryption"))
        self.assertIn("SAME QUESTION", self.run_("find", "Are databases encrypted?"))
        self.assertTrue(self.book().stale(L["How often are backups taken?"]))
        self.assertIn("NOTE Not for customers", self.run_("find", "backups taken"))
        i = L["How many people work for you?"]["id"]  # two answers from one day stay on the list until a person settles it
        self.assertIn(f"TWO ANSWERS {i}", self.run_("upkeep"))
        self.assertIn("DOUBT", self.run_("find", i))
        self.run_("fresh", i, "--by", "Lee")
        self.assertNotIn("TWO ANSWERS", self.run_("upkeep"))

    def test_other_columns_and_dates(self):
        p = self.temp("r.csv", "Entry Name,Response,Alternate Question 1,Alternate Question 2,Collection,SME,Last Updated,Status\n"
                      "Is it safe?,Yes it is,Is it secure?,,Security,Lee,13/02/2026,Published\nIs it fast?,Very,,,Product,,05/03/2026,Published\nIs it old?,No,,,Product,,01/03/2026,Archived\n")
        self.assertIn("1 left out, archived", self.run_("import", p, "--from", "Responsive"))
        self.assertEqual([(x["q"], x["on"], x.get("also")) for x in self.book().live()], [("Is it safe?", "2026-02-13", ["Is it secure?"]), ("Is it fast?", "2026-03-05", None)])
        one, unsure = A.dates(["Mar 5, 2026", "5 March 2026", "2026-03-05T10:00:00Z", "03/05/2026", "March 2026", "soon"])
        self.assertEqual(([one(x) for x in ("Mar 5, 2026", "5 March 2026", "2026-03-05T10:00:00Z", "03/05/2026", "March 2026", "soon", "99/99/2026")], unsure), (["2026-03-05"] * 4 + ["2026-03-01", "", ""], True))

    def test_out_and_back(self):
        self.run_("import", F("library backup.xlsx"), "--from", "Loopio", "--dates", F("library report.xlsx"), "--on", "2026-06")

        def whole():
            with open(os.path.join(self.t, "l.json"), encoding="utf-8") as f:
                return {x["question"]: {k: v for k, v in x.items() if k not in ("id", "source")} for x in json.load(f)}

        self.run_("export-library", "--out", os.path.join(self.t, "l.json"))
        was = whole()
        for ext in ("xlsx", "csv", "json"):
            p = os.path.join(self.t, "l." + ext)
            self.run_("export-library", "--out", p)
            first, self.d = self.d, os.path.join(self.t, "again " + ext)
            self.run_("init", "--name", "Again")
            self.run_("import", p, "--from", "the other")
            self.run_("export-library", "--out", os.path.join(self.t, "l.json"))
            self.assertEqual(whole(), was, ext)
            self.d = first
            self.run_("export-library", "--out", os.path.join(self.t, "l.json"))


class Big(Case):
    def test_near_misses_nothing(self):
        rnd = random.Random(2)
        L = [set(rnd.choices("abcdefghijklmnop", k=rnd.randrange(9))) for _ in range(150)]
        for least in (.6, .75):
            slow = [(i, j) for i in range(150) for j in range(i + 1, 150) if L[i] and len(L[i] & L[j]) / len(L[i] | L[j]) >= least]
            self.assertEqual(sorted(A.near(L, least)), slow)

    def test_thousands_of_answers(self):
        rnd = random.Random(1)
        W = "team data key server log region access backup alert policy risk vendor token audit network device change release".split()
        rows = ["Category,Question,Answer,Last Reviewed Date"] + [f"Topic {i % 40},How is {' '.join(rnd.sample(W, 5))} item{i} handled?,Handled by {' '.join(rnd.choices(W, k=20))}.,2026-10-01" for i in range(3000)]
        t = time.time()
        self.run_("import", self.temp("big.csv", "\n".join(rows)), "--from", "Loopio")
        self.run_("upkeep")
        o = self.run_("list")
        self.assertIn("Topic 7", o)
        self.assertLess(len(o), 28000)
        o = self.run_("list", "--all")
        self.assertLess(len(o), 28000)
        after = re.search(r"--after (A\d+)", o)[1]
        self.assertIn(f"A{int(after[1:]) + 1} ", self.run_("list", "--all", "--after", after))
        self.assertIn("75 answers", self.run_("list", "--topic", "Topic 7"))
        self.assertIn("SAME QUESTION", self.run_("find", re.search(r"How is [^?]*item2999[^?]*\?", rows[-1])[0]))
        self.assertLess(time.time() - t, 60)

    def test_long_output_says_it_was_cut(self):
        with open(self.temp("q.json", json.dumps([{"q": f"Is thing number {i} covered by {'something ' * 20}?"} for i in range(200)]))) as f:
            self.run_("open", f.name, "--customer", "Meridian", "--name", "m")
        o = self.run_("show", "m")
        self.assertIn("CUT HERE", o)
        self.assertLess(len(o), 28500)
        self.assertNotIn("CUT HERE", self.run_("--full", "show", "m"))


if __name__ == "__main__":
    unittest.main()
