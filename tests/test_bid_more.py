"""More tests for the RFP reader and the bid view: what went wrong when it was tried on real tenders, in texts that are made up here."""
import io, json, os, re, sys, unittest, zipfile
from xml.sax.saxutils import escape
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_bid import Bid, bid
from test_answers import A

WHO = bid.buyer(["Marlow County"])


class Reading(Bid):
    def rows(self, text, name="t.txt"):
        return self.find(name, text)[1]

    def held(self, text, name="t.txt"):
        return " ".join(bid.norm(r["t"]) for r in self.rows(text, name))

    def test_whose_duty(self):
        for s in ("County Data shall be encrypted at rest.", "Marlow County invoices must carry a purchase order number.", "The driver must sign and the County will keep a copy.", "Permits for the County shall be obtained by the Contractor."):
            self.assertFalse(bid.theirs(s, WHO), s)
        for s in ("The County staff will take part in testing.", "The County shall provide a desk."):
            self.assertTrue(bid.theirs(s, WHO), s)

    def test_asks_without_the_usual_words(self):
        for s in ("Do not staple the proposal.", "Contact with any other employee is cause for rejection.", "Prices are valid for 120 days.", "Each proposal contains a signed cover letter.", "Firms on the debarred list are not eligible.", "Submission of an offer constitutes acceptance of these terms."):
            self.assertIn(bid.norm(s), self.held(f"1. General Rules\n\n{s}\n"), s)

    def test_qualifications_are_gates(self):
        L = self.rows("2. Minimum Qualifications\n\nThe Proposer shall have run a ferry for five years.\n\n3. Work\n\nThe Contractor shall paint the pier.\n")
        self.assertEqual([r["guess"] for r in L], ["gate", "work"])

    def test_lines_that_come_back_are_not_all_page_headers(self):
        pages = "".join(f"--- PAGE {k} ---\nFerry Tender 14\nItem {k}\n\nThe boat shall carry {k * 10} cars.\n\nThe crew shall hold licence {k}.\n\nMandatory\n\nThe pier shall be lit at gate {k}.\n\nBidders shall answer with Yes or No.\n\nThe deck shall be washed on day {k}.\n\nThe horn shall sound {k} times.\n\nThe mast shall be {k} meters.\n\nThe rope shall be {k + 5} meters.\n\n{k} | P a g e\n" for k in range(1, 7))
        L, R = self.find("p.txt", pages)
        self.assertEqual([x["t"] for x in L if x.get("aside")][:1], ["Ferry Tender 14"])
        L = [x for x in L if not x.get("aside")]
        text = "\n".join(x["t"] for x in L)
        self.assertEqual(text.count("Mandatory"), 6)
        self.assertNotIn("Ferry Tender 14", text)
        self.assertNotIn("P a g e", text)
        self.assertEqual({r["page"] for r in R}, set(range(1, 7)))

    def test_a_table_without_titles_keeps_its_first_row(self):
        rows = [["General liability", "$2,000,000 per claim"], ["Professional liability", "$5,000,000 per claim"], ["Cyber liability", "$10,000,000 per claim"]]
        lead = "The Contractor shall carry this cover for the whole term of the contract."
        cell = lambda c: f"<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>"
        para = lambda t: f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>"
        word = para("6.3 Insurance") + para(lead) + "<w:tbl>" + "".join(f"<w:tr>{''.join(map(cell, r))}</w:tr>" for r in rows) + "</w:tbl>"
        o = io.BytesIO()
        with zipfile.ZipFile(o, "w") as z:
            z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            z.writestr("word/document.xml", f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{word}</w:body></w:document>')
        lines = "\n".join(" | ".join(r) for r in rows)
        ruled = "\n".join(f"| {' | '.join(r)} |" + ("\n|---|---|" if r is rows[0] else "") for r in rows)  # what a converter makes of it
        for name, data in (("a.txt", f"6.3 Insurance\n\n{lead}\n\n{lines}\n"), ("a.md", f"## 6.3 Insurance\n\n{lead}\n\n{ruled}\n"), ("a.docx", o.getvalue())):
            held = [bid.norm(r["t"]) for r in self.rows(data, name)]
            for r in rows:
                self.assertIn(bid.norm(" ".join(r)), held, name)

    def test_a_row_of_titles_is_still_one(self):
        for c in (["Criterion", "Points"], ["ID", "Requirement", "M/D"], ["", "2027", "2028"], ["Cost item", "Year 1", "Year 2"], ["Criterion", "Max points (100)"]):
            self.assertEqual(bid.titles(c), c)
        for c in (["Price", "35"], ["1", "Proof of insurance"], ["Proposals due", "January 29, 2027"], ["Response time", "4 hours"], ["Under $100,000", "Required"], ["Bond", "10%"]):
            self.assertEqual(bid.titles(c), [], c)

    def test_nothing_goes_missing_without_a_word(self):
        """The first row of a table, a line of two words, a blank to fill in, a page header: each is a row or in what was passed over."""
        page = "--- PAGE {0} ---\nBidders must sign in at the gate\n\nThe pier was painted in year {0} by the crew of boat {0}.\n\nIts deck is {0} meters long.\n\nThe store holds {0} ropes.\n\nThere are {0} lamps.\n\nThe {0} benches are new.\n\n"
        text = "1. Terms\n\nWorkers' compensation | As the law says\nAuto | Standard\n\nSubcontracting not allowed.\n\nSealed bids.\n\nBid bond | ______\n\nPerformance bond ............ $5,000\n\n" + "".join(page.format(k) for k in range(1, 7))
        self.run_("rfp", self.temp("n.txt", text), "--customer", "Ferry Co", "--name", "n")
        out = bid.norm(self.run_("matrix", "n", "--show", "passed") + self.run_("matrix", "n", "--show", "all"))
        for w in ("Workers' compensation As the law says", "Auto Standard", "Subcontracting not allowed", "Sealed bids", "Bid bond", "$5,000", "Bidders must sign in at the gate"):
            self.assertIn(w, out)

    def test_page_marks_and_tables_in_text(self):
        L = self.rows("[Page 1]\n1. Work\n\nThe boat shall float.\n\n[Page 2]\n\nItem | Requirement\nB-1 | The boat shall carry forty cars\n")
        self.assertEqual([r["page"] for r in L], [1, 2])
        self.assertEqual(L[1]["t"], "B-1 | The boat shall carry forty cars")

    def test_other_encodings(self):
        s = "1. Work\n\nThe Contractor shall repaint the café’s sign.\n"
        for e in ("cp1252", "utf-16"):
            self.assertIn("café", self.rows(s.encode(e))[0]["t"], e)

    def test_a_date_line_is_no_heading(self):
        self.assertIn("november 3, 2027", self.held("1. Dates\n\nPROPOSALS DUE NOVEMBER 3, 2027\n\nSee below.\n").lower())

    def test_contents_and_bold_lines_in_word(self):
        W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        p = lambda t, style="", bold=False: f'<w:p><w:pPr>{f"<w:pStyle w:val=%s/>" % (chr(34) + style + chr(34)) if style else ""}</w:pPr><w:r>{"<w:rPr><w:b/></w:rPr>" if bold else ""}<w:t xml:space="preserve">{escape(t)}</w:t></w:r></w:p>'
        body = p("Contents") + p("Scope\t3", "TOC1") + p("Insurance\t4", "TOC1") + p("Scope", "Heading1") + p("The boat shall float.") + p("Bidders must visit the pier by May 4, 2027", bold=True) + p("Insurance", "Heading1") + p("The Contractor shall insure the boat.")
        o = io.BytesIO()
        with zipfile.ZipFile(o, "w") as z:
            z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
            z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
            z.writestr("word/styles.xml", f'<w:styles {W}><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style><w:style w:type="paragraph" w:styleId="TOC1"><w:name w:val="toc 1"/></w:style></w:styles>')
            z.writestr("word/document.xml", f"<w:document {W}><w:body>{body}</w:body></w:document>")
        L, R = self.find("c.docx", o.getvalue())
        self.assertEqual(sum(x["t"].startswith("Scope") for x in L if not x.get("aside")), 1)
        self.assertTrue(any("visit the pier" in r["t"] for r in R))

    def test_numbered_titles_and_lists_after_them(self):
        L, R = self.find("h.txt", "4. Papers Required Before the Award\n\nEach bidder must provide every paper listed below. Late papers are not read.\n\nPP 1 Harbor permit.\n\nIt comes from the harbor master.\n\nPP 2 Crew list.\n\n5. How We Choose\n\nBids will be evaluated based on the following:\n• The strength of the hull\n• The age of the crew\n\nLetters:\n\n1. Cover Letter\n\n2. Price Letter\n\n3. Crew Letter\n")
        self.assertEqual([x["title"] for x in L if x.get("h")], ["Papers Required Before the Award", "How We Choose"])
        text = " ".join(r["t"] for r in R)
        for w in ("Harbor permit", "Crew list", "strength of the hull", "age of the crew"):
            self.assertIn(w, text)

    def test_size(self):
        import time
        t = time.time()
        self.assertEqual(len(self.rows("1. Work\n\n" + "\n\n".join(f"The Contractor shall lay plank {k} of the pier and oil it twice, once in spring and once before the winter storms come." for k in range(4000)))), 4000)
        self.assertLess(time.time() - t, 20)


class Dates(Bid):
    def set_(self, text, *a):
        return self.run_("rfp", self.temp("d.txt", text), "--customer", "Marlow County", *a)

    def test_notes_on_a_date(self):
        text = "1. Dates\n\nProposals are due on January 29, 2027.\n\nA mandatory site visit is held on December 3, 2026.\n\nThe contract shall start by March 1, 2027.\n"
        out = self.set_(text, "--due", "2027-03-01")
        self.assertIn("about something else", out)
        self.assertRegex(out, r"December 3, 2026\. \(THAT DAY HAS PASSED\)")
        out = self.run_("rfp", "--add", self.job_, "--due", "2027-01-29")
        self.assertNotIn("NOTE", out)
        self.assertIn('says "Proposals are due on January 29, 2027."', out)

    def test_a_date_that_reads_two_ways(self):
        self.assertIn("two ways", self.set_("1. Dates\n\nTenders must be received by 02/01/2027.\n", "--due", "2027-02-01"))
        self.assertNotIn("two ways", self.set_("1. Dates\n\nTenders must be received by 01/29/2027.\n", "--due", "2027-01-29", "--name", "b"))


class Sorting(Bid):
    def setUp(self):
        super().setUp()
        self.rfp()

    def test_an_addendum_names_places(self):
        cyber = self.row("Cyber liability")
        out = self.run_("rfp", self.temp("addendum.txt", f"Addendum 1\n\nSection {cyber['sec']} is changed. Cyber liability cover shall be at least $5,000,000.\n\nProposals are now due February 12, 2027.\n"), "--add", self.job_)
        self.assertRegex(out, rf"PLACES IT NAMES.*#{cyber['n']}\b")
        self.assertIn("February 12, 2027", out)

    def test_a_long_list_takes_few_readings(self):
        turns, left = 0, len(self.B()["rows"])
        while turns < 5:
            seen = [int(n) for n in re.findall(r"^#(\d+) \[", self.run_("matrix", self.job_), re.M)]
            if not seen:
                break
            turns += 1
            self.put({"n": f"{seen[0]}-{seen[-1]}", "owner": "Dana Reyes"})
        self.assertLessEqual(turns, 2, left)
        self.assertIn("Every candidate is sorted", self.run_("matrix", self.job_))

    def test_a_range_leaves_the_buyers_rows(self):
        n = self.row("The County shall review each deliverable")["n"]
        self.assertIn("Left alone, as the buyer's own", self.put({"n": f"{n - 1}-{n + 1}", "owner": "Dana Reyes"}))
        self.assertNotIn("kind", self.row("The County shall review each deliverable"))
        self.assertIn("needs something behind it", self.put({"n": f"{n - 1}-{n + 1}", "kind": "work", "meets": "yes"}, ok=False))

    def test_a_gate_is_always_a_must(self):
        n = self.row("SOC 2 Type II")["n"]
        self.put({"n": n, "kind": "gate", "must": False, "meets": "no"})
        self.assertIn("MUSTS WE DON'T MEET: 1", self.run_("bid", self.job_))

    def test_a_source_that_says_otherwise(self):
        self.run_("add", "--q", "Do you hold a SOC 2 Type II report?", "--a", "No, we don't have one yet.", "--pick", "No", "--by", "Priya Nair")
        self.put({"n": self.row("SOC 2 Type II")["n"], "meets": "yes", "from": ["A1"]})
        self.assertIn("in date: 0 of 1", self.run_("bid", self.job_))

    def test_points_and_their_total(self):
        p = self.temp("s.txt", "1. Evaluation Criteria\n\nCriterion | Points\nFit | 600\nPrice | 400\nTotal | 1,000\n\nInterviews may earn up to 200 additional points.\n")
        self.run_("rfp", p, "--customer", "Marlow County", "--name", "s")
        with open(os.path.join(self.d, "jobs", "s", "bid.json"), encoding="utf-8") as f:
            B = json.load(f)
        self.assertEqual(B["total"], 1000)
        fit, price = (next(r["n"] for r in B["rows"] if r["t"].startswith(w)) for w in ("Fit", "Price"))
        put = lambda *r: self.run_("matrix", "s", "-", stdin=json.dumps(r))
        put({"n": fit, "kind": "score"})
        self.assertIn("1000", self.run_("bid", "s"))  # what is missing is said
        put({"n": price, "kind": "score"}, *[{"n": r["n"], "kind": "score", "points": 200} for r in B["rows"] if "additional" in r["t"]])
        self.assertIn("together 1000 points", self.run_("bid", "s"))

    def test_unknown_rows_are_told_by_owner(self):
        self.put({"n": "1-60", "kind": "work", "owner": "Dana Reyes"})
        out = self.run_("bid", self.job_)
        self.assertRegex(out, r"Dana Reyes: \d+ rows")
        self.assertLess(len(out), 6000)

    def test_two_rfps_of_one_customer(self):
        self.run_("rfp", self.temp("two.txt", "1. Work\n\nThe Contractor shall paint the pier.\n"), "--customer", "Marlow County", "--name", "pier")
        q = self.temp("q.json", json.dumps([{"id": "1", "q": "What paint do you use?"}]))
        self.assertIn("--name", self.run_("open", q, "--customer", "Marlow County", ok=False))
        self.assertIn("Opened pier", self.run_("open", q, "--customer", "Marlow County", "--name", "pier"))

    def test_what_they_filled_in_covers_nothing(self):
        n = self.row("encrypted in transit")["n"]
        self.put({"n": n, "owner": "Priya Nair"})
        q = self.temp("q.csv", "Requirement,Response\nAll personal information must be encrypted in transit and at rest.,Choose\nHow is it encrypted?,\n")
        self.run_("open", q, "--customer", "Marlow County")
        self.assertIn("0 of 1 must covered", self.run_("status", self.job_))

    def test_the_page_says_first_what_matters(self):
        t = '"><img src=x onerror=alert(1)>'
        self.put({"n": self.row("SOC 2 Type II")["n"], "kind": "gate", "meets": "no", "need": t}, {"n": self.row("Cyber liability")["n"], "owner": t, "ask": t})
        self.run_("bid", self.job_)
        with open(os.path.join(self.d, "jobs", self.job_, "bid.html"), encoding="utf-8") as f:
            h = f.read()
        self.assertNotIn("<img", h)
        self.assertLess(h.index("Nobody has decided yet"), h.index("Musts we don"))


class SmallFaults(unittest.TestCase):
    """Found while filming a bid from start to finish."""

    def test_what_puts_a_bid_out(self):
        for want, s, over in (("gate", "Any proposal that does not meet every minimum qualification in this section will be rejected without further review.", "Terms / Who may propose"), ("work", "The Contractor shall hold a progress meeting each week and send notes within two days.", "Project"),
                              ("work", "The Contractor shall move seven years of readings from the present system.", "Moving the data"), ("gate", "The Proposer shall have five years of experience with utilities.", "Who may propose"),
                              ("gate", "The Proposer shall hold a state license.", "Who may propose"), ("terms", "The Contractor shall maintain insurance.", "Terms")):
            self.assertEqual(bid.kind(s, over), want, s)

    def test_better_than_they_ask(self):
        bid.A = A
        for want, x, t, src in ((True, "72 hours", "Tell us within 72 hours.", "We tell customers within 48 hours."), (False, "72 hours", "Tell us within 72 hours.", "We tell customers within 5 days."), (False, "72 hours", "Keep logs for 72 hours.", "We answer within 48 hours."),
                                (False, "72 hours", "Tell us within 72 hours.", "We answer within 48 hours, or within 10 days."), (True, "5 years", "At least five years of experience.", "In business since 2014."), (False, "5 years", "At least five years of experience.", "In business since 2025."), (False, "5 years", "Keep records for five years.", "In business since 2014.")):
            self.assertEqual(bid.better(x, t, [src]), want, (t, src))


if __name__ == "__main__":
    import unittest
    unittest.main()
