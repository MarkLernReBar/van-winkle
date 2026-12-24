"""How the library and the questionnaires hold up when facts change: replaced policies, corrections, replies, imports, second copies."""
import csv, json, os, shutil, sys, unittest
from unittest import mock

from test_answers import A, Case, files


class Base(Case):
    def add(self, q, a, pick=None, by="Priya Nair", on="2026-11-01", **k):
        return self.run_("add", "--q", q, "--a", a, "--by", by, "--on", on, *(["--pick", pick] if pick else []), *[x for n, v in k.items() for x in ("--" + n, v)]).split()[0]

    def open(self, *qs, customer="Meridian Health", name="j", extra=()):
        p = self.temp(name + "-q.json", json.dumps([q if isinstance(q, dict) else {"q": q} for q in qs]))
        return self.run_("open", p, "--customer", customer, "--name", name, *extra)

    def form(self, *qs, customer="Meridian Health", name="j", head=("ID", "Question", "Yes/No", "Comments")):
        p = self.table(name + ".csv", head, *[(i, q, "", "") for i, q in enumerate(qs, 1)])
        return self.run_("open", p, "--customer", customer, "--name", name)

    def table(self, name, *rows):
        p = os.path.join(self.t, name)
        with open(p, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(rows)
        return p

    def doc(self, text, title="Incident policy", on="2026-06-01"):
        return self.run_("doc", self.temp("p.txt", text), "--title", title, "--on", on)

    def approve(self, *n, job="j"):
        return self.run_("approve", job, *n, "--by", "Sam")

    def sheet(self, cells, who="Priya Nair", job="j", review=False, by=None, ok=True, name="s.xlsx"):
        p = os.path.join(self.t, name)
        self.run_("sheet", job, who, *(["--review"] if review else []), "--out", p)
        f = files.read(p)
        with open(p, "wb") as h:
            h.write(f.write({(f.sheets[0].name, r, c): v for (r, c), v in cells.items()}))
        return self.run_("back", job, p, "--by", by or who, ok=ok)

    def on(self, day):
        return mock.patch.dict(os.environ, ANSWERS_TODAY=day)


class Changed(Base):
    def setUp(self):
        super().setUp()
        self.doc("Policy.\n\nWe notify customers within 72 hours.")
        self.a = self.add("Do you have a Dallas data center?", "Yes. We run a data center in Dallas.", "Yes")
        self.c = self.add("Who hosts you?", "We host with Amazon Web Services.")
        self.open("Do you have a Dallas data center?", "How fast do you notify?", "Who hosts you?")
        self.run_("fill", "j", "--same")
        self.fill("j", {"n": 2, "answer": "We notify customers within 72 hours.", "from": ["D1:2"]})

    def test_each_kind_of_change_is_named_and_stops_the_export(self):
        self.approve("1-3")
        self.assertIn("j (Meridian Health): #1", self.run_("retire", self.a, "--why", "Left Dallas"))
        self.assertIn("j (Meridian Health): #3", self.run_("add", "--q", "Who hosts you?", "--a", "We host with Microsoft Azure.", "--by", "Priya", "--on", "2026-12-20"))
        self.assertIn("j (Meridian Health): #2", self.doc("Policy, new.\n\nScope.\n\nWe notify customers within 48 hours.", on="2026-12-20"))
        out = os.path.join(self.t, "o.csv")
        t = self.run_("export", "j", "--out", out, ok=False)
        for w in ("#1 #2 #3", "retired: Left Dallas", '"We notify customers within 72 hours."', '"We notify customers within 48 hours."', "Microsoft Azure"):
            self.assertIn(w, t)
        self.assertFalse(os.path.exists(out))
        self.assertIn("CHANGED SINCE IT WAS WRITTEN", self.run_("status", "j"))
        self.assertIn("#1 #2 #3", self.run_("status"))
        self.assertIn("OPEN QUESTIONNAIRE j", self.run_("upkeep"))
        t = self.run_("keep", "j")
        self.assertIn("NOT KEPT", t)
        b = self.book()
        self.assertEqual([x["a"] for x in b.live()], ["We host with Microsoft Azure."])
        self.assertIn("NOT APPROVED", self.approve("1-3"))
        self.approve("1-3", "--over")
        self.run_("export", "j", "--out", out)

    def test_clean_leaves_them_out(self):
        self.doc("Policy.\n\nWe notify customers within 48 hours.", on="2026-12-20")
        self.assertIn("#2", self.run_("approve", "j", "--clean", "--by", "Sam"))
        self.assertEqual([self.job("j")[n]["state"] for n in (1, 2, 3)], ["approved", "draft", "approved"])

    def test_the_same_words_elsewhere_flag_nothing(self):
        self.approve("1-3")
        t = self.doc("Policy, 2027 edition.\n\nScope: all staff.\n\nIntro here. We notify customers  within 72 hours.\n\nMore.", on="2026-12-20")
        self.assertNotIn("RESTS", t)
        self.assertEqual(self.run_("status", "j").count("CHANGED"), 0)
        self.run_("export", "j", "--out", os.path.join(self.t, "o.csv"))

    def test_what_the_library_learned_from_a_document(self):
        self.approve("1-3")
        self.run_("keep", "j")
        i = next(x["id"] for x in self.book().live() if "72" in x["a"])
        t = self.doc("Policy.\n\nWe notify customers within 48 hours.", on="2026-12-20")
        self.assertIn(f"RESTS ON IT {i}", t)
        self.assertIn(f"ITS SOURCE CHANGED {i}", self.run_("upkeep"))
        self.open("How fast do you notify?", customer="Third Co", name="k")
        self.assertIn("0 questions", self.run_("fill", "k", "--same"))
        self.run_("fresh", i, "--by", "Priya Nair")
        self.assertNotIn("ITS SOURCE CHANGED", self.run_("upkeep"))

    def test_an_answer_without_a_source_on_record_still_meets_the_new_policy(self):
        i = self.add("When are customers told of a breach?", "We notify customers within 72 hours of it.")
        t = self.doc("Policy.\n\nWe notify customers within 48 hours.", on="2026-12-20")
        self.assertIn(f"DISAGREES, 72 hours against 48 hours\n   {i}", t)
        self.open("When are customers told of a breach?", customer="Third Co", name="k")
        self.assertIn("0 questions", self.run_("fill", "k", "--same"))

    def test_keep_and_a_correction_of_the_same_day(self):
        self.approve("1-3")
        self.run_("add", "--q", "Who hosts you?", "--a", "We host with Microsoft Azure.", "--by", "Priya")
        self.run_("keep", "j")
        self.assertIn("Azure", self.run_("find", "Who hosts you?"))

    def test_a_retired_answer_does_not_come_back_as_new(self):
        i = self.add("How fast do you notify?", "Within 72 hours.")
        self.approve("1-3")  # drawn from the policy, not from the answer
        self.run_("retire", i, "--why", "Legal took it back")
        self.run_("keep", "j")
        self.assertFalse([x for x in self.book().live() if "72" in x["a"]])

    def test_the_words_that_were_approved(self):
        self.approve("1-3")
        p = os.path.join(self.d, "jobs", "j", "job.json")
        J = A.load(p)
        J["questions"][0]["answer"] = "Yes. We run nine data centers in Dallas."
        A.save(p, J)
        self.assertIn("#1 the words are not the ones Sam approved", self.run_("export", "j", ok=False))
        self.approve("1")
        self.run_("export", "j")

    def test_a_folder_from_before(self):
        self.approve("1-3")
        p = os.path.join(self.d, "jobs", "j", "job.json")
        J = A.load(p)
        for q in J["questions"]:
            for k in ("drawn", "seal", "seq"):
                q.pop(k, None)
        A.save(p, J)
        self.run_("export", "j")
        with self.on("2026-12-26"):
            self.run_("add", "--q", "Who hosts you?", "--a", "We host with Microsoft Azure.", "--by", "Priya")
            self.assertIn("#3", self.run_("export", "j", ok=False))
            self.run_("keep", "j")
            self.assertIn("Azure", self.run_("find", "Who hosts you?"))

    def test_a_kept_answer_does_not_trip_over_itself(self):
        self.fill("j", {"n": 3, "answer": "We host with Amazon Web Services only.", "from": [self.c]})
        self.approve("1-3")
        self.run_("keep", "j")
        self.assertNotIn("CHANGED SINCE", self.run_("status", "j"))
        self.run_("export", "j")
        self.assertIn("used again", self.run_("keep", "j"))


class Replies(Base):
    def setUp(self):
        super().setUp()
        self.doc("Policy.\n\nWe notify affected customers of a breach within 72 hours.")
        self.i = self.add("Is data encrypted at rest?", "Yes. AES-256.", "Yes")

    def test_a_note_does_not_replace_a_draft(self):
        notes = ["ok as is, nothing else", "yes free", "dont have time for this one, can you draft something", "Use the DR plan, the other number was aspirational"]
        qs = [f"Is part {i} encrypted at rest?" for i in "ABCD"]
        self.open(*qs)
        self.fill("j", *[{"n": n, "answer": "Yes. AES-256.", "from": [self.i], "ask": "Priya Nair", "why": "Is it all of it?"} for n in range(1, 5)])
        items = len(self.book().items)
        t = self.sheet({(4 + n, 5): x for n, x in enumerate(notes, 1)})
        J = self.job("j")
        self.assertEqual([J[n]["answer"] for n in J], ["Yes. AES-256."] * 4)
        self.assertEqual([J[n]["state"] for n in J], ["draft", "check", "check", "check"])
        self.assertEqual(len(self.book().items), items)
        self.assertIn("1 draft confirmed", t)
        self.assertIn("aspirational", self.run_("status", "j"))
        self.approve("--clean")
        self.assertNotIn("aspirational", json.dumps([q for q in self.job("j").values() if q["state"] == "approved"]))

    def test_merging_a_reply(self):
        self.open("Are the backups encrypted at rest?")
        self.fill("j", {"n": 1, "answer": "Yes. AES-256.", "from": [self.i], "ask": "Priya Nair", "why": "How often are keys rotated?"})
        self.sheet({(5, 5): "Keys are rotated every 90 days."})
        self.fill("j", {"n": 1, "answer": "Yes. AES-256, with keys rotated every 90 days.", "from": [self.i]}, ok=False)
        self.fill("j", {"n": 1, "answer": "Yes. AES-256, with keys rotated every 90 days.", "from": [self.i, "R1"]})
        self.assertIn("Priya Nair said", self.run_("show", "j", "1"))
        self.run_("view", "j")
        self.approve("1")
        self.run_("keep", "j")
        self.assertIn("90 days", self.run_("find", "backups encrypted"))

    def test_a_reply_against_a_document(self):
        self.open("Will you notify affected customers of a breach within a day?")
        self.fill("j", {"n": 1, "ask": "Priya Nair", "why": "How fast?"})
        n = len(self.book().items)
        self.assertIn("72 hours", self.sheet({(5, 5): "Yes, we notify affected customers of a breach within 24 hours."}))
        q = self.job("j")[1]
        self.assertEqual((q["state"], len(self.book().items)), ("check", n))
        self.assertIn("24 hours", q["flags"][-1])
        self.approve("--clean")
        self.assertEqual(self.job("j")[1]["state"], "check")

    def test_words_against_the_pick(self):
        self.form("Is data encrypted at rest?", "Is there a firewall?")
        self.run_("fill", "j", "--same")
        t = self.sheet({(5, 7): "Changed", (5, 8): "No, not encrypted."}, who="Sam", review=True)
        self.assertIn("the pick says Yes", t)
        self.assertEqual(self.job("j")[1]["state"], "check")
        self.assertIn("AES-256", self.book().items[self.i]["a"])

    def test_the_wrong_column(self):
        self.open("Are you FedRAMP authorized?", "Do you own a boat?", "Do you own a car?")
        self.fill("j", *[{"n": n, "ask": "Priya Nair", "why": "?"} for n in (1, 2, 3)])
        t = self.sheet({(5, 6): "No, not FedRAMP authorized", (6, 3): "No boats here."}, ok=False)
        self.assertIn('"No, not FedRAMP authorized" is in column F', t)
        self.assertIn('column C says "No boats here."', t)
        self.assertIn("#3 still blank", t)
        self.assertNotIn("#1 still blank", t)

    def test_free_text_in_the_ok_column(self):
        self.open("Is data encrypted at rest?")
        self.run_("fill", "j", "--same")
        self.assertIn("Ask what they meant", self.sheet({(5, 7): "yes but add TLS"}, who="Sam", review=True, ok=False))
        self.assertEqual(self.job("j")[1]["state"], "draft")

    def test_an_ordinary_answer_still_goes_straight_in(self):
        self.open("Do you own a boat?", "Do you have a cafe?")
        self.fill("j", *[{"n": n, "ask": "Priya Nair", "why": "?"} for n in (1, 2)])
        self.sheet({(5, 5): "We own one boat, used by the sales team.", (6, 5): "Yes"})
        self.assertEqual([q["state"] for q in self.job("j").values()], ["draft", "draft"])

    def test_three_rows_with_one_name(self):
        head = ("Section", "Question", "Response")
        self.run_("open", self.table("r.csv", head, *[(f"Reference {i}", "Contact name", "") for i in (1, 2, 3)]), "--customer", "Zed", "--name", "j")
        self.fill("j", *[{"n": n, "ask": "Priya Nair", "why": "?"} for n in (1, 2, 3)])
        self.sheet({(5, 5): "Ann Ode", (6, 5): "Bo Lind", (7, 5): "Cy Marsh"})
        self.assertEqual([q["answer"] for q in self.job("j").values()], ["Ann Ode", "Bo Lind", "Cy Marsh"])
        self.approve("1-3")
        self.run_("keep", "j")
        self.assertEqual({x["a"] for x in self.book().live()} & {"Ann Ode", "Bo Lind", "Cy Marsh"}, {"Ann Ode", "Bo Lind", "Cy Marsh"})
        self.run_("learn", self.table("p.csv", head, *[(f"Reference {i}", "Contact phone", f"555-010{i}") for i in (1, 2, 3)]), "--customer", "Zed", "--on", "2026-10-01")
        self.assertEqual(sum("555-010" in x["a"] for x in self.book().live()), 3)


class Drafts(Base):
    def test_a_draft_is_not_learned_as_sent(self):
        i = self.add("Is data encrypted at rest?", "Yes. AES-256.", "Yes")
        self.form("Do you encrypt laptops and phones?", "Is data encrypted at rest?", "Is there a firewall?")
        self.fill("j", {"n": 1, "pick": "Yes", "answer": "Yes, everywhere.", "from": [i]}, {"n": 2, "pick": "Yes", "answer": "Yes. AES-256.", "from": [i]})
        self.approve("2")
        out = os.path.join(self.t, "final.csv")
        self.assertIn("final DRAFT.csv", self.run_("export", "j", "--draft", "--out", out))
        self.assertFalse(os.path.exists(out))
        shutil.copy(os.path.join(self.t, "final DRAFT.csv"), out)
        self.assertIn("j #1.", self.run_("learn", out, "--customer", "Meridian Health", "--on", "today"))
        self.assertFalse([x for x in self.book().live() if "everywhere" in x["a"]])


class Imports(Base):
    HEAD = ("Stack", "Category", "Question", "Answer", "Language", "Last Review Date", "Last Updated Date")

    def bring(self, *rows, head=None, extra=()):
        return self.run_("import", self.table("lib.csv", head or self.HEAD, *rows), "--from", "Loopio", *extra)

    def test_two_products(self):
        rows = [("Payroll", "Limits", "How many users are included?", "Unlimited users", "English", "2026-09-01", ""), ("Time Tracking", "Limits", "How many users are included?", "Up to 500", "English", "2026-09-02", "")]
        t = self.bring(*rows)
        self.assertIn("Payroll, Time Tracking", t)
        self.assertIn("NOT BROUGHT IN: Language", t)
        self.assertEqual({x["a"] for x in self.book().live()}, {"Unlimited users", "Up to 500"})
        self.assertIn("for Time Tracking", self.run_("find", "How many users are included?"))
        self.bring(*rows)
        self.assertEqual(len(self.book().items), 2)
        self.open("How many users are included?")
        self.assertIn("0 questions", self.run_("fill", "j", "--same"))

    def test_another_customers_price(self):
        self.run_("config", "customers", '{"Brightwater Dental": ["Brightwater"], "Kestrel Foods": ["Kestrel"]}')
        t = self.bring(("Old", "", "What is the total cost?", "For Brightwater, the annual fee is $48,000.", "", "2026-09-01", ""), ("Old", "", "What is the total cost?", "For Kestrel, the annual fee is $61,000.", "", "2026-09-02", ""),
                       ("Old", "", "Will you train our staff?", "Yes, Brightwater staff are trained online.", "", "2026-09-01", ""))
        self.assertIn("2 answers hold a price", t)
        L = {x["a"]: x.get("about") for x in self.book().live()}
        self.assertEqual(L, {"For Brightwater, the annual fee is $48,000.": "Brightwater Dental", "For Kestrel, the annual fee is $61,000.": "Kestrel Foods", "Yes, {customer} staff are trained online.": None})
        self.open("What is the total cost?")
        self.assertIn("0 questions", self.run_("fill", "j", "--same"))
        self.open("What is the total cost?", customer="Kestrel Foods", name="k")
        self.run_("fill", "k", "--same")
        self.assertIn("$61,000", self.job("k")[1]["answer"])

    def test_never_reviewed_is_not_reviewed_when_edited(self):
        t = self.bring(("A", "", "Is it safe?", "Yes, it is.", "", "2026-09-01", "2026-12-01"), ("A", "", "Is it fast?", "Very, we think.", "", "", "2026-12-01"))
        self.assertIn("NEVER REVIEWED: 1 answer", t)
        b = self.book()
        self.assertEqual([b.stale(x) for x in sorted(b.live(), key=lambda x: x["q"])], [True, False])

    def test_merge_fields(self):
        self.bring(("A", "", "Will we have a manager?", "{{company}} will have a named manager.", "", "2026-09-01", ""))
        self.assertEqual(self.book().live()[0]["a"], "{customer} will have a named manager.")

    def test_out_holds_everything(self):
        self.run_("config", "customers", '{"Kestrel Foods": ["Kestrel"]}')
        self.bring(("Old", "", "What is the total cost?", "For Kestrel, the annual fee is $61,000.", "", "2026-09-02", ""))
        i = self.add("Do you have a Dallas office?", "Yes, in Dallas.")
        self.run_("retire", i, "--why", "Closed")
        j = self.add("Do you own a boat?", "Yes, one boat.")
        self.open("Do you own a fine boat?")
        self.fill("j", {"n": 1, "answer": "Yes, one fine boat.", "from": [j]})
        self.approve("1")
        for ext in ("xlsx", "csv", "json"):
            p = os.path.join(self.t, "l." + ext)
            t = self.run_("export-library", "--out", p)
            for w in ("1 retired", "1 approved for one customer", "1 answer name one", "2 answers in use"):
                self.assertIn(w, t)
            L = {x["q"]: x["state"] for x in A.table(p)[0]}
            self.assertEqual(L, {"What is the total cost?": "Active", "Do you own a boat?": "Active", "Do you own a fine boat?": "Only in this questionnaire, not in the library", "Do you have a Dallas office?": "Retired: Closed"})
            self.d, was = os.path.join(self.t, "again " + ext), self.d
            self.run_("init", "--name", "Again")
            self.run_("import", p, "--from", "the other")
            self.assertEqual({x["q"]: x.get("about") for x in self.book().live()}, {"What is the total cost?": "Kestrel Foods", "Do you own a boat?": None})
            self.d = was


class Contradictions(Base):
    TRUE = [("What is your recovery time objective?", "Our recovery time objective is 4 hours."), ("What is your recovery point objective?", "Our recovery point objective is 1 hour."),
            ("Do you report hires in West Orland?", "Yes. Hires are reported within 5 days."), ("Do you report hires in Orland?", "Yes. Hires are reported within 7 days."),
            ("How long are audit logs kept?", "Audit logs are kept for 13 months."), ("How fast are low priority tickets answered?", "Low priority tickets are answered within 3 days."),
            ("How fast are high priority tickets answered?", "High priority tickets are answered within 2 hours."), ("When was Payroll released?", "It was first released in 2009."), ("When was Scheduling released?", "It was first released in 2019.")]
    PAIRS = [("What is your RTO?", "Our recovery time objective is 8 hours."), ("What is your uptime commitment?", "99.95% monthly availability."), ("What uptime do you guarantee?", "We commit to 99.9% monthly availability."),
             ("How many people work for you?", "We have around 260 employees."), ("How many employees do you have?", "Tidewell has 304 employees."), ("Do you support direct deposit?", "Yes, to up to 5 accounts per employee."),
             ("How many accounts can an employee split direct deposit across?", "Up to 3 accounts.")]

    def test_found_and_not_made_up(self):
        for q, a in self.TRUE:
            self.add(q, a)
        self.assertEqual(self.book().clashes(), [])
        for q, a in self.PAIRS:
            self.add(q, a)
        self.assertEqual({(x["id"], y["id"]) for x, y, _ in self.book().clashes()}, {("A1", "A10"), ("A11", "A12"), ("A13", "A14"), ("A15", "A16")})

    def test_against_a_document_and_settled_for_good(self):
        i = self.add("How long are backups retained?", "Backups are retained for 90 days.")
        k = self.add("Do you support customer-managed encryption keys?", "Yes, on request.", "Yes")
        t = self.doc("# Backups\n\nBackups are kept for 35 days, then deleted.\n\nCustomer-managed encryption keys are not supported.", "Retention")
        self.assertIn("90 days against 35 days", t)
        self.assertIn(k, t)
        self.run_("dismiss", i, "D1:2", ok=False)
        self.run_("dismiss", i, "D1:2", "--by", "Priya Nair")
        self.run_("dismiss", "D1:3", k, "--by", "Priya Nair")
        self.assertEqual(self.book().clashes(), [])
        self.run_("add", "--q", "How long are backups retained?", "--a", "Backups are retained for 60 days.", "--by", "Priya Nair")
        self.assertEqual(len(self.book().clashes()), 1)

    def test_an_answer_that_quotes_the_document_does_not_contradict_it(self):
        self.doc("Database backups are kept for 35 days, then deleted.", title="Retention policy")
        self.add("Are database backups kept, and then deleted, in 60 days or more?", "Database backups are kept for 35 days, then deleted.", pick="No")
        self.assertEqual(self.book().clashes(), [])

    def test_the_same_twice(self):
        self.add("Do you back up all customer data?", "Yes, every night to a second region.")
        self.add("Do you back up customer data?", "Yes, every night to a second region.")
        self.assertIn("THE SAME TWICE A1", self.run_("upkeep"))


class Copies(Base):
    def test_a_second_copy_brings_everything(self):
        a, b, c = self.add("Do you have a Dallas data center?", "Yes, in Dallas."), self.add("Do you serve France?", "Yes, everywhere."), self.add("Who hosts you?", "Amazon hosts us.")
        copy = os.path.join(self.d, "library (Sam's copy $(touch X)).jsonl")
        shutil.copy(os.path.join(self.d, "library.jsonl"), copy)
        with open(copy, "a") as f:
            for i, kv in ((a, {"gone": "Left Dallas"}), (b, {"note": "Not for hospitals", "doubt": "No."}), (c, {"a": "Oracle hosts us.", "on": "2026-12-20"}), ("A4", {"q": "Do you own a boat?", "a": "No.", "source": "Sam said", "on": "2026-12-20"}), ("A4", {"note": "Really"})):
                f.write(json.dumps({"id": i, "at": "2026-12-22", "set": kv}) + "\n")
        self.add("Do you own a car?", "Yes, one.")
        self.add("Who hosts you?", "Microsoft hosts us.", on="2026-12-22")
        t = self.run_("upkeep")
        self.assertIn("'\"'\"'", t)
        self.assertNotIn('"' + copy, t)
        self.assertIn("1 retired", self.run_("import", copy, "--from", "the other copy"))
        x = self.book().items
        self.assertTrue(x[a]["gone"])
        self.assertEqual((x[b]["note"], x[b]["doubt"], x[c]["a"], x[c]["doubt"]), ("Not for hospitals", "No.", "Microsoft hosts us.", "Oracle hosts us."))
        self.assertEqual({y["q"]: y.get("note") for y in x.values() if "own" in y["q"]}, {"Do you own a car?": None, "Do you own a boat?": "Really"})
        self.assertIn("nothing new", self.run_("import", copy, "--from", "the other copy"))

    def test_one_number_twice(self):
        a = self.add("Do you encrypt?", "Yes. AES-256.")
        with open(os.path.join(self.d, "library.jsonl"), "a") as f:
            f.write(json.dumps({"id": a, "at": "2026-12-23", "set": {"q": "Do you train models on our data?", "a": "No.", "source": "Bo said", "on": "2026-12-23"}}) + "\n" + json.dumps({"id": a, "at": "2026-12-23", "set": {"note": "Ask Bo"}}) + "\n")
        self.assertIn("two different answers called A1", self.run_("list", ok=False))
        self.assertIn("train models", self.run_("repair"))
        self.run_("repair", "--yes")
        self.assertEqual({x["id"]: (x["q"], x.get("note")) for x in self.book().live()}, {"A1": ("Do you encrypt?", None), "A2": ("Do you train models on our data?", "Ask Bo")})

    def test_other_copies_are_named(self):
        self.add("Do you encrypt?", "Yes. AES-256.")
        self.open("Do you encrypt?", "Do you own a boat?")
        j = os.path.join(self.d, "jobs", "j")
        shutil.copy(os.path.join(j, "job.json"), os.path.join(j, "job (1).json"))
        self.run_("fill", "j", "--same")
        A.save(os.path.join(self.d, "vanwinkle-LAPTOP.json"), {"name": "Tidewell", "customers": {"Orbis": []}})
        t = self.run_("status", "j")
        self.assertIn("It differs at #1.", t)
        self.assertIn("different in it: customers", t)

    def test_documents_mixed_up(self):
        self.doc("Backups are kept for 35 days.", "Backup policy")
        with open(os.path.join(self.d, "sources", "D1.txt"), "w") as f:
            f.write("Files are kept for 7 years.\n")
        self.assertIn('not the one that was added as "Backup policy"', self.run_("find", "D1:1"))

    def test_a_clock_that_ran_ahead(self):
        with self.on("2027-01-05"):
            self.run_("add", "--q", "Who hosts you?", "--a", "Amazon.", "--by", "Tomo")
        self.assertIn("changed", self.run_("add", "--q", "Who hosts you?", "--a", "Azure.", "--by", "Priya"))

    @unittest.skipIf(os.name == "nt", "no such limit there")
    def test_a_full_disk_keeps_all_or_nothing(self):
        import resource, subprocess
        self.add("Do you encrypt?", "Yes.")
        lib = os.path.join(self.d, "library.jsonl")
        size = os.path.getsize(lib)
        p = self.table("past.csv", ("Question", "Response"), *[(f"Do you cover case {i} in region {i}?", "Yes, we cover it.") for i in range(200)])
        r = subprocess.run([sys.executable, A.__file__, "--dir", self.d, "learn", p, "--customer", "H", "--on", "2026-11-01"], capture_output=True, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (size + 5000, size + 5000)))
        self.assertEqual((r.returncode, os.path.getsize(lib)), (1, size))


class Again(Base):
    def test_a_second_version(self):
        self.add("Do you encrypt data at rest?", "Yes. AES-256.")
        self.add("Who hosts the service?", "Amazon hosts the service.")
        self.add("How often are backups tested each year?", "Backups are tested 2 times a year.")
        qs = ["Do you encrypt data at rest?", "Who hosts the service?", "How often are backups tested each year?", "Do you own a boat?"]
        self.open(*qs)
        self.run_("fill", "j", "--same")
        self.approve("1-3")
        self.run_("export", "j")
        self.run_("add", "--q", "Who hosts the service?", "--a", "Oracle hosts the service.", "--by", "Priya")
        t = self.open(qs[0], qs[1], "How often are full backups tested each year?", "Do you keep bees?", name="k")
        self.assertIn("2 questions are the same, 1 changed, 1 new, 1 gone. 1 answer approved then", t)
        J = self.job("k")
        self.assertEqual([J[n]["state"] for n in J], ["draft", "open", "open", "open"])
        self.fill("k", {"n": 3, "answer": "Backups are tested 2 times a year.", "from": ["A3"]})
        self.assertNotIn("TOLD BEFORE", self.run_("status", "k"))
        self.run_("add", "--q", "How often are backups tested each year?", "--a", "Backups are tested 4 times a year.", "--by", "Priya")
        self.fill("k", {"n": 3, "answer": "Backups are tested 4 times a year.", "from": ["A3"]})
        self.assertIn("NOT WHAT THEY WERE TOLD BEFORE", self.run_("status", "k"))
        self.assertNotIn("SENT ONE BEFORE", self.open(*qs, customer="Zed", name="z"))


class Reviews(Base):
    def setUp(self):
        super().setUp()
        for i, by in enumerate(("Priya Nair", "Priya Nair", "Priya Nair", "Tomo Eld"), 1):
            self.add(f"Is widget {i} covered by plan {i}?", f"Yes, plan {i} covers it.", "Yes", by=by, on="2025-06-01")

    def test_by_person(self):
        t = self.run_("upkeep")
        self.assertIn("Priya Nair 3, Tomo Eld 1", t)
        self.assertIn("1 out of date", self.run_("upkeep", "--owner", "tomo"))
        self.assertIn("There is", self.run_("upkeep", "--owner", "Zoe", ok=False))
        self.run_("fresh", "A1", "A2", "--by", "Priya Nair")
        self.assertIn("2 out of date", self.run_("upkeep"))
        self.run_("fresh", "A1", "A99", "--by", "Priya Nair", ok=False)

    def test_a_sheet_for_the_library(self):
        t = self.sheet({(5, 7): "Yes", (6, 7): "Changed", (6, 8): "Yes, plan 9 covers it.", (7, 7): "Changed", (7, 8): "No longer."}, job="library", ok=False)
        b = self.book()
        self.assertEqual((b.stale(b.items["A1"]), b.items["A2"]["a"], b.items["A3"]["a"]), (False, "Yes, plan 9 covers it.", "Yes, plan 3 covers it."))
        self.assertIn("the pick is Yes", t)
        self.run_("sheet", "library", "Zoe", ok=False)

    def test_how_often_it_was_used(self):
        self.open("Is widget 4 covered by plan 4?")
        self.fill("j", {"n": 1, "answer": "Yes, plan 4 covers it.", "from": ["A4"]})
        self.assertIn("A4 since 2026-06-01, used in 1 questionnaire", self.run_("upkeep"))


if __name__ == "__main__":
    unittest.main()
