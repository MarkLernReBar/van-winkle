"""What a quick approval must not let through: vague replies, a reviewer's no, facts that a change made wrong."""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_checks import A, Base, files


class Slips(Base):
    def sheet_back(self, name, **cells):
        self.run_("sheet", "j", name, "--out", self.p)
        f = files.read(self.p)
        with open(self.p, "wb") as h:
            h.write(f.write({(f.sheets[0].name, 5, files.col(c)): v for c, v in cells.items()}))
        return self.run_("back", "j", self.p, "--by", name)

    def setUp(self):
        super().setUp()
        self.p = os.path.join(self.d, "s.xlsx")

    def asked(self):
        self.ask("What is your limit of liability?")
        self.fill("j", {"n": 1, "ask": "Ines Falk", "why": "legal"})

    def test_vague_replies_are_not_answers(self):
        for x in ("As per our MSA", "per policy", "Already answered above", "It's in the MSA, use that", "Not sure, think 12 months", "Same as last year", "the usual UAT", "me probably, or Tomas", "Not in writing. Call me", "leave it blank"):
            with self.subTest(x):
                self.asked()
                self.sheet_back("Ines Falk", E=x)
                self.assertEqual(self.job("j")[1]["state"], "ask")
                self.assertNotIn(x, self.run_("list", "--all"))
                self.run_("forget", "j", "--yes")

    def test_a_colleagues_words_are_read_before_they_go_out(self):
        self.asked()
        self.sheet_back("Ines Falk", E="Our liability is limited to the fees paid in the last 12 months.")
        self.assertIn("COLLEAGUE'S OWN WORDS", self.run_("status", "j"))
        self.assertIn("0 approved", self.run_("approve", "j", "--clean", "--by", "Sam Ortiz"))
        self.assertIn("1 approved", self.run_("approve", "j", "1", "--by", "Sam Ortiz"))

    def review(self, **cells):
        self.add("Are all staff screened?", "Yes. All staff are screened before they start.", "Yes")
        self.ask("Are all staff screened?")
        self.run_("fill", "j", "--same")
        self.run_("sheet", "j", "Omar", "--review", "--out", self.p)
        if cells.pop("first", None):
            self.run_("approve", "j", "1", "--by", "Sam Ortiz")
        f = files.read(self.p)
        with open(self.p, "wb") as h:
            h.write(f.write({(f.sheets[0].name, 5, files.col(c)): v for c, v in cells.items()}))
        return self.run_("back", "j", self.p, "--by", "Omar Reyes")

    def test_a_no_counts_after_approval(self):
        self.review(first=True, G="No")
        self.assertEqual(self.job("j")[1]["state"], "check")

    def test_yes_with_words_beside_it_is_kept(self):
        t = self.review(G="Yes", H="Except our support contractor in Canada, who starts in March.")
        self.assertIn("contractor in Canada", t)
        self.assertIn("contractor in Canada", self.run_("status", "j"))

    def test_what_a_new_policy_took_out(self):
        self.doc("Hosting", "The service runs in our data center in Dallas.", on="2026-01-01")
        self.add("Where are your servers?", "Our servers are in Dallas, Texas.")
        self.assertIn('STILL SAYS "Dallas"', self.doc("Hosting", "The service runs in our data center in Phoenix.", on="2026-12-01"))

    def test_a_note_can_go(self):
        self.add("Do you hedge?", "Yes, we hedge.")
        self.run_("add", "--q", "Do you hedge?", "--a", "Yes, we hedge.", "--by", "Sam Ortiz", "--note", "DO NOT USE")
        self.assertIn("DO NOT USE", self.run_("find", "A1"))
        self.run_("add", "--q", "Do you hedge?", "--a", "No, we stopped.", "--by", "Sam Ortiz", "--note", "")
        self.assertNotIn("DO NOT USE", self.run_("find", "A1"))

    def test_struck_out_text_is_gone(self):
        self.assertEqual(A.untagged("Capped at <s>24 months</s> 12 months"), "Capped at 12 months")

    def test_a_template_is_not_an_answer(self):
        self.add("Who is our contact?", "[Name], [title], will be your contact.")
        self.ask("Who is our contact?")
        self.assertIn("blank to fill in", self.fill("j", {"n": 1, "answer": "[Name], [title], will be your contact.", "from": ["A1"]}, ok=False))

    def test_the_opposite_question(self):
        for theirs, ours in (("Is all of our data kept inside the United States?", "Is customer data ever stored outside the United States?"), ("Are shared administrator accounts prohibited?", "Do you allow shared administrator accounts?")):
            bad, flags = self.draft((ours, "No", "No. We never do that."), "No", "No. We never do that.", q=theirs)
            self.assertIn("opposite question", " ".join(flags))
            bad, flags = self.draft((ours, "No", "No. We never do that."), "Yes", "Yes. We never do that.", q=theirs)
            self.assertNotIn("Right only if", " ".join(flags))

    def test_two_answers_in_one_form(self):
        self.add("How many trial runs do you do?", "We do three trial runs. We do two trial runs.")
        self.ask("How many trial runs does the migration include?", "What does the migration include, and how many trial runs?")
        self.fill("j", {"n": 1, "answer": "The migration includes three trial runs.", "from": ["A1"]}, {"n": 2, "answer": "The migration includes two trial runs.", "from": ["A1"]})
        self.assertIn("CONTRADICTION #1 and #2", self.run_("status", "j"))

    def test_honest_short_replies_are_answers(self):
        for x in ("In the US only", "In the event of a breach, within 72 hours", "Per our policy, 72 hours", "Depends on the plan: 4 hours on Enterprise, 8 on Standard", "Already in place since 2022", "Last tested last year, no critical findings", "The usual cap is the fees paid in the last 12 months.", "Same as production: AES-256", "Later releases are quarterly", "Write access is limited to admins", "Me Linh Tran, CISO", "Refer to trust.example.com", "Certificate attached"):
            self.assertFalse(A.aside(x), x)
        for x in ("In the MSA", "in the shared drive", "as per policy", "depends on the customer", "same as last year", "the usual", "already sent it", "later today", "12 I think"):
            self.assertTrue(A.aside(x), x)

    def test_confirmed_answers_please_confirm(self):
        p = self.csv("f.csv", ["Question", "Yes/No", "Comments"], ["Please confirm that customer data is encrypted.", "", ""], ["Do you encrypt laptops?", "", ""])
        self.run_("open", p, "--customer", "Meridian Health", "--name", "j")
        self.fill("j", {"n": 1, "ask": "Ines Falk", "why": "?"})
        self.assertIn("1 answer from", self.sheet_back("Ines Falk", D="Yes", E="Confirmed"))

    def test_the_same_review_taken_in_twice(self):
        self.review(G="Changed", H="Yes. All staff are screened before their first day.")
        self.assertEqual(self.job("j")[1]["state"], "approved")
        self.run_("back", "j", self.p, "--by", "Omar Reyes")
        self.assertEqual(self.job("j")[1]["state"], "approved")

    def test_one_customers_account_manager(self):
        self.add("Who will be our account manager?", "Lena Moss, lena@example.com")
        self.ask("Who will be our account manager?")
        self.assertIn("LEFT FOR A PERSON", self.run_("fill", "j", "--same"))

    def test_levels_and_objectives_are_no_contradiction(self):
        self.add("Our service levels", "4 hours for the core service. 1 hour for the core service. We respond to medium severity tickets within 4 hours. We respond to high severity tickets within 1 hour. 85 healthcare customers. 1,100 customers.")
        self.ask("What is your recovery time objective?", "What is your recovery point objective?", "How fast do you respond to medium severity tickets?", "How fast do you respond to high severity tickets?", "How many healthcare customers do you have?", "How many customers do you have?")
        self.fill("j", *[{"n": n, "answer": a, "from": ["A1"]} for n, a in enumerate(("4 hours for the core service.", "1 hour for the core service.", "We respond to medium severity tickets within 4 hours.", "We respond to high severity tickets within 1 hour.", "85 healthcare customers.", "1,100 customers."), 1)])
        self.assertNotIn("CONTRADICTION", self.run_("status", "j"))

    def test_an_answer_turned_round_is_not_a_shorter_one(self):
        self.add("Do backups leave the United States?", "Backups do not leave the United States, and the restore copies stay in Ohio.")
        self.ask("Do backups leave the United States?")
        self.fill("j", {"n": 1, "answer": "Backups leave the United States.", "from": ["A1"]})
        self.run_("approve", "j", "1", "--by", "Sam Ortiz")
        self.assertIn("CHANGED", self.run_("keep", "j"))


if __name__ == "__main__":
    unittest.main()
