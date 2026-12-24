"""Tests for the requirements matrix and the bid view, on an RFP of 25 pages and more that is made up here: the county, the rules and the people don't exist."""
import io, json, os, re, sys, textwrap, zipfile
from xml.sax.saxutils import escape
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_answers import A, Case
import bid

# {{...}} is something the county asks of us, <<...>> its own duty. The rest is information.
SPEC = """# Introduction and Instructions
## Purpose
Marlow County runs a door-to-door ride service for residents who can't use the fixed bus routes. About 2,900 people are registered and the service carries roughly 410 trips on a weekday. The present scheduling software was bought in 2014 and its maker has announced that support ends in 2028.
The County seeks a hosted scheduling and dispatch system, the services to put it in place, and support for the years after. The words "shall" and "must" mark a mandatory requirement. "Should" marks something the County values and does not insist on.
## Schedule
| Event | Date
| RFP issued | December 1, 2026
| {{Pre-proposal conference (attendance is mandatory) | December 15, 2026, 10:00 a.m.}}
| {{Last day for written questions | January 8, 2027, 4:00 p.m.}}
| Answers posted | January 15, 2027
| {{Proposals due | January 29, 2027, 2:00 p.m.}}
| Notice of intent to award | March 12, 2027
## Questions
{{All questions shall be sent in writing to the Procurement Officer at rides-rfp@marlow.example no later than 4:00 p.m. on January 8, 2027.}} <<The County will post answers to all questions as an addendum on its purchasing page.>> {{Proposers shall not contact any other County employee about this RFP.}} Statements made by telephone are not binding on anyone.
## Submission of Proposals
{{Proposals must be received by the Procurement Officer no later than 2:00 p.m. Central Time on January 29, 2027.}} {{Late proposals will not be opened.}} {{The Proposer must submit one (1) signed original, four (4) paper copies and one electronic copy in PDF format on a USB drive.}} {{The outside of the package shall be marked with the RFP number and the name of the Proposer.}} {{Proposals sent by fax or e-mail will be rejected.}}
{{The technical proposal shall not exceed forty (40) pages, not counting resumes and forms.}} {{Text must be at least 11 point with margins of one inch.}} {{The cost proposal must be in a separate sealed envelope.}}
{{The following forms must be completed, signed and returned with the proposal:
- Form A, Proposer Information
- Form B, Non-Collusion Affidavit (notarized)
- Form C, Certificate of Insurability
- Form D, Cost Proposal}}
{{A proposal that omits any of these forms may be found non-responsive.}}
## Changes and Withdrawal
{{A Proposer may withdraw its proposal only by written request received before the deadline.}} {{Proposals shall remain valid for one hundred twenty (120) days after the deadline.}} {{Each Proposer is responsible for checking the purchasing page for addenda and must acknowledge every addendum in its cover letter.}}
## Costs of Preparation
<<The County shall not be liable for any cost incurred in preparing a proposal.>> <<The County reserves the right to cancel this RFP at any time.>>
# Minimum Qualifications
## Pass or Fail
Proposals are checked against this section before they are scored.
{{The Proposer must have at least five (5) years of experience providing scheduling software for paratransit or a comparable demand-response service.}}
{{The Proposer must have at least three (3) live customers in the United States, each carrying 300 or more trips on a weekday.}}
{{The Proposer must hold a current SOC 2 Type II report covering the system proposed.}}
{{The Proposer shall be authorized to do business in the State before a contract is signed.}}
{{Failure to meet any of these minimum qualifications will result in rejection of the proposal.}}
## Debarment
{{By signing its proposal the Proposer certifies that neither it nor its principals are debarred or suspended from federal or state contracts.}}
# Scope of Work
## The Service Today
Trips are booked by telephone from 7:00 a.m. to 5:00 p.m. on weekdays. Eleven call takers and four dispatchers work in one room at the transit garage. The fleet is 46 cutaway buses and 9 vans. Drivers carry tablets bought in 2023. Fares are paid in cash or with a pre-paid balance. About one trip in nine is cancelled on the day of travel, and the present system can't fill the gap that leaves.
The service area is the whole county, 1,180 square miles, of which about a third has no reliable mobile signal. Rides to dialysis and other standing appointments make up two fifths of all trips.
## Functional Requirements
The table lists what the system has to do. M marks a mandatory requirement and D a desirable one.
%FUNCTIONS%
## Hosting and Security
{{The Contractor shall host the system in data centers located in the United States.}} {{The system must be available 99.9 percent of the time in each calendar month, not counting maintenance announced seven days ahead.}} {{All personal information must be encrypted in transit and at rest.}} {{The Contractor shall notify the County of a breach of personal information within twenty-four (24) hours of discovery.}} {{The Contractor will have an independent firm carry out a penetration test every year and give the County a summary.}} {{Recovery after a disaster shall take no more than four hours.}} <<The County will name a security contact within ten days of award.>>
{{Multi-factor authentication is required for every user with administrative rights.}} {{The Contractor must return all County data in a common format within thirty days after the contract ends and then destroy its copies.}}
## Implementation
{{The Contractor shall deliver a project plan within fifteen (15) business days of the notice to proceed.}} {{The plan must include at a minimum:
- a schedule with milestones
- the names and roles of the project team
- a plan for moving data from the present system
- a test plan}}
{{The Contractor's project manager shall attend a weekly status meeting.}} <<The County shall provide a project lead and access to subject matter staff.>> <<The County shall review each deliverable within ten business days.>> {{The system must be in full use no later than October 1, 2027.}} {{The Contractor is expected to run both systems side by side for at least thirty days.}}
## Training
{{The Contractor shall train all dispatchers and call takers on site before the system goes live.}} {{Training materials must be provided in English and Spanish.}} {{Proposers should offer refresher training in each later year.}}
## Support
{{Support by telephone must be available from 5:00 a.m. to 11:00 p.m., every day of the year.}} {{A problem that stops dispatch shall be answered within fifteen minutes.}} {{The Contractor shall report each month on calls received, time to answer and time to solve.}}
%BACKGROUND%
# Proposal Format and Content
## Order
{{Proposals shall follow the order below and use the same headings.}}
## Cover Letter
{{Include a cover letter signed by a person who can bind the firm.}}
## Experience
{{Describe three projects of similar size finished in the last five years.}} {{For each, give the name and telephone number of a contact who may be called.}}
## Approach
{{Explain how you will move riders, addresses and standing orders from the present system.}} {{Describe how the schedule is rebuilt when a bus breaks down.}}
## Key Personnel
{{Provide resumes for the project manager, the lead trainer and the lead engineer.}} {{Key personnel may not be replaced without the County's prior written approval.}}
## Cost
{{Complete Form D.}} {{The cost proposal must list all one-time and yearly costs for five years.}} {{Costs not listed will not be paid.}}
# Evaluation and Award
## Method
<<A committee of County staff will score each proposal that passes Section 2.>> <<The County will notify all Proposers of the result.>> {{The three highest-ranked Proposers may be required to give a demonstration at the transit garage.}}
## Criteria
Proposals are scored on the criteria below, for a total of 100 points.
| Criterion | Maximum points
| {{Experience and references | 20}}
| {{Functional fit | 30}}
| {{Implementation and training | 15}}
| {{Hosting, security and support | 10}}
| {{Cost | 25}}
## Protests
{{A protest must be filed in writing within seven (7) days of the notice of intent to award.}}
# Contract Terms
## Term
The first term is three years. The County may extend it twice, for one year each time.
## Payment
{{The Contractor shall send invoices monthly, in arrears, with the purchase order number.}} <<The County shall pay undisputed invoices within thirty days.>> {{The Contractor may not charge for travel unless the County has agreed to it in writing.}}
## Insurance
{{The Contractor shall maintain, at its own cost, the insurance below for as long as the contract runs.}}
| Coverage | Minimum limit
| {{Commercial general liability | $1,000,000 per occurrence}}
| {{Automobile liability | $1,000,000 combined single limit}}
| {{Cyber liability | $10,000,000 per claim}}
{{The County shall be named as an additional insured.}} {{Certificates must be delivered before work begins.}}
## Indemnification
{{The Contractor agrees to indemnify, defend and hold harmless the County against claims arising from its negligence.}}
## Records
{{The Contractor shall keep all records of the work for six years and make them available for audit.}}
## Assignment
{{No part of the contract may be assigned without written consent.}}
## Termination
<<The County may end the contract for convenience with thirty days' notice.>> {{If the Contractor fails to perform, the County may withhold payment.}}
## Governing Law
{{Any claim shall be brought in the courts of Marlow County.}}
# Attachments
{{Proposers must also review the draft agreement in Attachment 4 and state any exceptions in the cover letter.}}"""

AREAS = {"Booking": ["record a trip request in under one minute", "warn the call taker when a rider's eligibility has run out", "offer the rider up to three pick-up times", "keep standing orders and skip them on holidays", "store a rider's mobility needs and apply them to the choice of vehicle"],
         "Scheduling": ["build the next day's runs for the whole fleet without help", "respect the pick-up window set for each rider", "hold a vehicle's wheelchair places against its seats", "keep any rider's time on board under ninety minutes", "fill a cancelled place from the waiting list"],
         "Dispatch": ["show every vehicle on a map with its next three stops", "move a trip from one run to another by dragging it", "flag a run that is more than ten minutes behind", "send a changed run to the driver's tablet at once", "keep a log of who changed what and when"],
         "Driver tablet": ["work without a signal and catch up when it returns", "take a signature or a photo at drop-off", "read the next address aloud", "record mileage at every stop", "lock itself after two minutes without use"],
         "Riders": ["let riders book and cancel by web and by telephone keypad", "call or text the rider when the vehicle is ten minutes away", "present its web pages so that they meet WCAG 2.1 level AA", "show a rider their balance and last ten trips", "offer all messages in English and Spanish"],
         "Reports": ["produce the yearly federal ridership report", "export any list to Excel", "show on-time performance by day, run and driver", "keep three years of trips available without a request", "limit each report to the staff allowed to see it"]}


def functions():
    out = ["| ID | Area | Requirement | M/D"]
    for a, (area, L) in enumerate(AREAS.items(), 1):
        for k, x in enumerate(L, 1):
            out.append("| {{FR-%d.%02d | %s | The system %s %s. | %s}}" % (a, k, area, "should" if k == 4 else "shall", x, "D" if k == 4 else "M"))
    return "\n".join(out)


def background():
    """What makes these documents long: pages that ask for nothing."""
    out = ["## Background on the County"]
    towns = "Alder Bend, Brookfall, Carrow, Dunmere, Eastlow, Fennick, Garrow Mills, Hartsedge, Inverlane, Joss Hollow, Kettle Creek, Larkfield, Mossgate, Norbury, Oxbow, Pell River, Quarry End, Rushmoor, Saltby, Thornleigh, Underhill, Vale Cross".split(", ")
    for k, t in enumerate(towns):
        out.append(f"{t} lies {4 + 3 * k} miles from the county seat and has about {900 + 730 * k:,} residents. Its riders make {12 + 5 * k} trips on a usual weekday, most of them in the morning. The town's own shuttle ran until {2009 + k} and was folded into the county service after that. The roads there are paved except for a stretch by the river, which floods in some springs. " + " ".join(f"In {y} the town saw {210 + 17 * k + 9 * n} rides a month in winter and {260 + 19 * k + 8 * n} in summer, with the usual dip around the harvest and a small rise when the clinic on the main street opened its second wing." for n, y in enumerate(range(2016, 2026))))
        out.append(f"The clinic, the senior center and the food store in {t} account for {31 + k} percent of the rides there. A bench and a sign stand at each of them. Riders from {t} have asked for later evening trips in each of the last {2 + k % 4} yearly surveys, and the transit office has tried them twice, once in the summer of 2019 and once last year, with mixed results that are described in the short range plan.")
    return "\n".join(out)


def parts():
    """The RFP as (kind, text): 1 and 2 for headings, p, li, row."""
    s = SPEC.replace("%FUNCTIONS%", functions()).replace("%BACKGROUND%", background())
    return [(1, l[2:]) if l.startswith("# ") else (2, l[3:]) if l.startswith("## ") else ("li", l[2:]) if l.startswith("- ") else ("row", l[2:]) if l.startswith("| ") else ("p", l) for l in s.split("\n")]


bare = lambda s: re.sub(r"\{\{|\}\}|<<|>>", "", s)


def truth():
    s = "\n".join(t for _, t in parts())
    flat = lambda x: bid.norm(re.sub(r"\n", " ", x))
    return [flat(x) for x in re.findall(r"\{\{(.*?)\}\}", s, re.S)], [flat(x) for x in re.findall(r"<<(.*?)>>", s, re.S)]


def as_word():
    """Written the way Word does it: headings and lists numbered by Word, so that no number is in the text."""
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    run = lambda t: f'<w:r><w:t xml:space="preserve">{escape(t)}</w:t></w:r>'
    para = lambda t, ppr="": f"<w:p><w:pPr>{ppr}</w:pPr>" + run(t[:len(t) // 2]) + run(t[len(t) // 2:]) + "</w:p>"
    body, table = [para("MARLOW COUNTY TRANSIT", '<w:pStyle w:val="Title"/>'), para("Request for Proposals 2027-014: Paratransit Scheduling and Dispatch")], []
    for k, t in parts() + [("p", "")]:
        t = bare(t)
        if table and k != "row":
            body.append("<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc>{para(c)}</w:tc>" for c in r) + "</w:tr>" for r in table) + "</w:tbl>")
            table = []
        if k == "row":
            table.append(t.split(" | "))
        elif t:
            body.append(para(t, {1: '<w:pStyle w:val="Heading1"/>', 2: '<w:pStyle w:val="Heading2"/>', "li": '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="2"/></w:numPr>'}.get(k, "")))
    level = lambda i, fmt, text: f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/><w:lvlText w:val="{text}"/></w:lvl>'
    style = lambda i, n, more="": f'<w:style w:type="paragraph" w:styleId="{i}"><w:name w:val="{n}"/><w:pPr>{more}</w:pPr></w:style>'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    fs = {"[Content_Types].xml": f'{head}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/><Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/></Types>',
          "_rels/.rels": f'{head}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="{rel}/officeDocument" Target="word/document.xml"/></Relationships>',
          "word/_rels/document.xml.rels": f'{head}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="{rel}/styles" Target="styles.xml"/><Relationship Id="r2" Type="{rel}/numbering" Target="numbering.xml"/></Relationships>',
          "word/styles.xml": f"{head}<w:styles {W}>" + style("Title", "Title") + style("Heading1", "heading 1", '<w:numPr><w:numId w:val="1"/></w:numPr>') + style("Heading2", "heading 2", '<w:numPr><w:ilvl w:val="1"/><w:numId w:val="1"/></w:numPr>') + "</w:styles>",
          "word/numbering.xml": f"{head}<w:numbering {W}>" + f'<w:abstractNum w:abstractNumId="0">{level(0, "decimal", "%1.")}{level(1, "decimal", "%1.%2")}</w:abstractNum><w:abstractNum w:abstractNumId="1">{level(0, "bullet", "•")}</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num></w:numbering>',
          "word/document.xml": f"{head}<w:document {W}><w:body>{''.join(body)}</w:body></w:document>"}
    o = io.BytesIO()
    with zipfile.ZipFile(o, "w", zipfile.ZIP_DEFLATED) as z:
        for n, x in fs.items():
            z.writestr(n, x)
    return o.getvalue()


def as_text():
    """What comes out of a PDF: broken lines, a header and a footer on every page, a contents list."""
    lines, a, b = ["REQUEST FOR PROPOSALS 2027-014", "", "TABLE OF CONTENTS", ""], 0, 0
    n = [0, 0]
    toc, body = [], []
    for k, t in parts():
        t = bare(t)
        if k in (1, 2):
            n = [n[0] + 1, 0] if k == 1 else [n[0], n[1] + 1]
            num = f"{n[0]}.0" if k == 1 else f"{n[0]}.{n[1]}"
            toc.append(f"{num} {t} {'.' * (60 - len(t))} {2 + len(body) // 44}")
            body += ["", f"{num} {t.upper() if k == 1 else t}", ""]
        elif k == "li":
            body += textwrap.wrap("• " + t, 88)
        elif k == "row":
            body += [t.replace(" | ", "   ")]
        else:
            body += textwrap.wrap(t, 88) + [""]
    lines += toc + [""] + body
    out, page = [], 0
    for i in range(0, len(lines), 44):
        page += 1
        out += [f"--- PAGE {page} ---", "Marlow County   RFP 2027-014 Paratransit Scheduling", ""] + lines[i:i + 44] + ["", f"Page {page}"]
    return "\n".join(out) + "\n", page


class Bid(Case):
    def setUp(self):
        super().setUp()
        self.old = os.environ.get("ANSWERS_TODAY")
        os.environ["ANSWERS_TODAY"] = "2026-12-24"
        self.addCleanup(lambda: os.environ.pop("ANSWERS_TODAY") if self.old is None else os.environ.update(ANSWERS_TODAY=self.old))
        self.docx = self.temp("rfp.docx", as_word())
        self.job_ = "marlow-county-2026-12"

    def rfp(self, *a, **k):
        return self.run_("rfp", self.docx, "--customer", "Marlow County", *a, **k)

    def B(self):
        with open(os.path.join(self.d, "jobs", self.job_, "bid.json"), encoding="utf-8") as f:
            return json.load(f)

    def row(self, words):
        return next(r for r in self.B()["rows"] if words in r["t"])

    def put(self, *rows, ok=True):
        return self.run_("matrix", self.job_, "-", stdin=json.dumps(rows), ok=ok)

    def advise(self, ok=True, **d):
        return self.run_("bid", self.job_, "-", stdin=json.dumps(d), ok=ok)

    def library(self):
        self.run_("add", "--q", "Do you hold a SOC 2 Type II report?", "--a", "Yes. Our SOC 2 Type II report covers the hosted system.", "--pick", "Yes", "--by", "Priya Nair")
        self.run_("add", "--q", "How much cyber insurance do you carry?", "--a", "We carry $5,000,000 of cyber liability coverage.", "--by", "Dana Reyes")
        self.run_("add", "--q", "Where is the system hosted?", "--a", "In two data centers in the United States.", "--by", "Priya Nair", "--on", "2024-01-05")

    def find(self, name, data):
        L = bid.places(bid.blocks(self.temp(name, data)))
        return L, bid.hunt(L, ["Marlow County"])


class Finding(Bid):
    def test_word_and_pdf_text_miss_nothing(self):
        text, pages = as_text()
        self.assertGreaterEqual(pages, 25)
        for name, data in (("rfp.docx", as_word()), ("rfp.txt", text)):
            L, C = self.find(name, data)
            want, not_ours = truth()
            have = [(bid.norm(r["t"]), r) for r in C]
            for w in want:
                if name == "rfp.txt":
                    w = w[:60]  # columns are gone from a PDF's text, so rows of a table run together
                hit = [r for t, r in have if w in t or w.replace(" ", "") in t.replace(" ", "")]
                self.assertTrue(hit, f"{name}: {w}")
                self.assertFalse(all(r.get("theirs") for r in hit), f"{name}, taken for the county's: {w}")
            for w in not_ours:
                self.assertFalse([t for t, r in have if w in t and not r.get("theirs")], f"{name}, taken for ours: {w}")
            extra = [t for t, r in have if not r.get("theirs") and not any(w[:60] in t or t in w for w in want)]
            self.assertLess(len(extra), 8, extra)

    def test_text_with_a_blank_after_every_line(self):
        """Some PDFs come out this way, and it cuts sentences in half."""
        text = "\n\n".join((
            "2.5    As prescribed, every Standard Form in this tender document, listed on page three, must be",
            "          fully completed and signed by a person with the authority to bind the tendering company.",
            "          The equipment offered shall come from one maker, who is to be named in the letter, and the",
            "          Original Equipment Manufacturer must confirm in writing that spares are kept for ten years.",
            "          The bidder must answer calls within these times, measured from the moment a call is made:",
            "          Category             Response             Resolution",
            "          Urgent               15 minutes           1 hour",
            "                                                                        21",
            "2.6 BIDDERS ARE REQUIRED TO SUBMIT THEIR TAX NUMBER",
            "          The bid must contain the documents below, scanned, in PDF format.",
            "          a) Compliance statement as per Annexure A",
            "          b) Bidder information form as per Annexure B",
            "          Form 4: Completed, attached and signed"))
        L, C = self.find("loose.txt", text)
        have = [bid.norm(r["t"]) for r in C]
        for w in ("must be fully completed and signed by", "the Original Equipment Manufacturer must confirm", "Urgent 15 minutes 1 hour", "REQUIRED TO SUBMIT THEIR TAX", "Bidder information form", "Form 4: Completed"):
            self.assertTrue([t for t in have if w in t], (w, have))

    def test_what_was_passed_over_can_be_read(self):
        self.rfp()
        held = [bid.norm(r["t"]) for r in self.B()["rows"]]
        out, after = "", 0
        while True:
            o = self.run_("matrix", self.job_, "--show", "passed", "--after", after, "--n", 20)
            out += o
            after += 20
            if "MORE:" not in o:
                break
        self.assertIn("The County may end the contract for convenience", out)
        self.assertNotIn("Late proposals will not be opened", out)
        whole = bid.norm(out)
        for x in bid.places(bid.blocks(self.docx)):  # every passage is on one list or the other
            if not x.get("h") and len(x["t"].split()) > 2 and x.get("cells") != (x["cols"] or None):  # but not a table's first row
                first = bid.norm(bid.split(x["t"])[0])
                self.assertTrue(any(first in t for t in held) or first[:200] in whole, first)

    def test_places(self):
        L, C = self.find("rfp.docx", as_word())
        at = lambda w: next(r for r in C if w in r["t"])
        self.assertEqual((at("signed original")["sec"], at("signed original")["head"]), ("1.4", "Submission of Proposals"))
        self.assertEqual(at("SOC 2 Type II")["sec"], "2.1")
        self.assertRegex(at("Cyber liability")["at"], r"^table \d, row 4$")
        L, C = self.find("rfp.txt", as_text()[0])
        self.assertEqual((at("SOC 2 Type II")["sec"], at("SOC 2 Type II")["head"]), ("2.1", "Pass or Fail"))
        self.assertGreater(at("Any claim shall")["page"], 20)
        self.assertFalse([r for r in C if "RFP 2027-014 Paratransit" in r["t"] or "....." in r["t"]])

    def test_kinds_and_wishes(self):
        L, C = self.find("rfp.docx", as_word())
        at = lambda w: next(r for r in C if w in r["t"])
        self.assertEqual([at(w)["guess"] for w in ("five (5) years of experience", "four (4) paper copies", "host the system in data", "indemnify", "Functional fit")], ["gate", "submit", "work", "terms", "score"])
        self.assertFalse(at("refresher training")["must"])
        self.assertTrue(at("Late proposals")["must"])

    def test_markdown_excel_and_csv(self):
        L, C = self.find("a.md", "# RFP\n\n## <a name='x'></a>2.1 Insurance\n\nThe **Contractor** must\nhold [insurance](http://x.example). See the site.\n\nItem | Due\n--- | ---\nProject plan | Within 30 days\n")
        self.assertEqual([(r["t"], r["sec"]) for r in C], [("The Contractor must hold insurance.", "2.1"), ("Project plan | Within 30 days", "2.1")])
        L, C = self.find("a.csv", "ID,Requirement,Priority\n1.1,Exports to Excel,Mandatory\n1.2,Dark theme,Optional\n")
        self.assertEqual([(r["t"], r["must"]) for r in C], [("1.1 | Exports to Excel | Mandatory", True), ("1.2 | Dark theme | Optional", False)])
        with self.assertRaises(A.Bad):
            bid.blocks(self.temp("a.pdf", b"%PDF-1.7 \0"))

    def test_sentences(self):
        self.assertEqual(bid.split("See Sec. 3.1 of No. 12. It ends at 2:00 p.m. Central Time. U.S. firms only? Yes."), ["See Sec. 3.1 of No. 12.", "It ends at 2:00 p.m. Central Time.", "U.S. firms only?", "Yes."])

    def test_whose_duty(self):
        who = bid.buyer(["Marlow County"])
        for s in ("The County shall provide a desk.", "Marlow County will pay within 30 days.", "Upon award, the Agency shall name a contact.", "The County's Procurement Officer shall open the bids."):
            self.assertTrue(bid.theirs(s, who), s)
        for s in ("The County shall reject late proposals.", "The County requires the Contractor to wear badges.", "The County's Contractor shall sign.", "The County shall be named and the Contractor shall send proof.", "The Contractor shall help the County.", "State law must be followed by the Contractor."):
            self.assertFalse(bid.theirs(s, who), s)


class Matrix(Bid):
    def test_opens_a_job_and_shows_the_dates(self):
        out = self.rfp()
        self.assertIn("January 29, 2027", out)
        self.assertIn("NAMED IN IT BUT NOT GIVEN TO US: Attachment 4", out)
        self.assertIn("set aside as the buyer's own duties", out)
        self.assertIn("isn't among the dates", self.run_("rfp", "--add", self.job_, "--due", "2027-01-30"))
        self.assertNotIn("isn't among", self.run_("rfp", "--add", self.job_, "--due", "2027-01-29", "--ask-by", "2027-01-08"))
        self.assertIn("already a job", self.rfp(ok=False))
        self.assertIn("already in", self.run_("rfp", self.docx, "--add", self.job_, ok=False))

    def test_an_addendum_adds_only_what_is_new(self):
        self.rfp()
        n = len(self.B()["rows"])
        p = self.temp("addendum 1.txt", "Addendum 1\n\nLate proposals will not be opened.\n\nThe Proposer must also submit a safety plan.\n")
        self.assertIn("1 said before", self.run_("rfp", p, "--add", self.job_))
        self.assertEqual(len(self.B()["rows"]), n + 1)
        self.assertEqual(self.row("Late proposals")["also"], ["addendum 1.txt, line 3"])

    def test_nothing_goes_missing(self):
        self.rfp()
        rows = self.B()["rows"]
        out = self.run_("bid", self.job_)
        self.assertIn(f"NOT SORTED YET: {sum(not r.get('theirs') for r in rows)} of", out)
        self.put({"n": [r["n"] for r in rows if not r.get("theirs")], "owner": "Dana Reyes"})
        self.assertIn("Every candidate is sorted", self.run_("matrix", self.job_))
        self.assertNotIn("NOT SORTED", self.run_("bid", self.job_))
        self.put({"n": 5, "out": "Only the date they answer"})
        self.assertIn("OUT, Only the date", self.run_("matrix", self.job_, "--show", "out"))
        self.assertIn("say why", self.put({"n": 6, "out": " "}, ok=False))

    def test_refuses_words_that_are_not_in_the_rfp(self):
        self.rfp()
        self.assertIn("isn't in the RFP", self.put({"words": "The Proposer must hold an ISO 27001 certificate.", "kind": "gate"}, ok=False))
        self.assertIn("section 3.1", self.put({"words": "About one trip in nine is cancelled on the day of travel", "kind": "work", "owner": "Priya Nair"}))
        self.assertIn("already", self.put({"words": "Late proposals will not be opened."}, ok=False))
        self.assertIn("no field called sorce", self.put({"n": 1, "sorce": "A1"}, ok=False))

    def test_a_yes_needs_something_behind_it(self):
        self.rfp()
        self.library()
        soc, cyber, host = (self.row(w)["n"] for w in ("SOC 2 Type II", "Cyber liability", "host the system in data"))
        self.assertIn("needs something behind it", self.put({"n": soc, "meets": "yes"}, ok=False))
        self.assertIn("there is no source A99", self.put({"n": soc, "meets": "yes", "from": ["A99"]}, ok=False))
        self.assertIn("by is a person", self.put({"n": soc, "meets": "yes", "by": "Claude"}, ok=False))
        self.assertIn("what is missing", self.put({"n": cyber, "meets": "partly", "from": "A2"}, ok=False))
        self.put({"n": soc, "meets": "yes", "from": ["A1"]}, {"n": cyber, "meets": "yes", "from": ["A2"]}, {"n": host, "meets": "yes", "from": ["A3"]})
        out = self.run_("bid", self.job_)
        self.assertIn("they say $10000000", out.replace(",", ""))
        self.assertIn("A3 is out of date", out)
        self.assertIn("in date: 1 of 3", out)  # the other two have something to look at
        self.run_("retire", "A1", "--why", "The report ran out")
        out = self.run_("bid", self.job_)
        self.assertIn("A1 was retired", out)
        self.assertIn("in date: 0 of 3", out)

    def test_the_countys_duties_are_not_ours(self):
        self.rfp()
        n = self.row("The County shall review each deliverable")["n"]
        self.assertIn("the buyer's own duty", self.put({"n": n, "meets": "unknown"}, ok=False))
        self.assertIn(f"#{n} ", self.run_("matrix", self.job_, "--show", "theirs"))
        self.assertNotIn(f"#{n} ", self.run_("matrix", self.job_, "--n", "400"))
        self.put({"n": n, "kind": "work", "ours": "Their ten days are in our schedule"})
        self.assertEqual(self.row("The County shall review each deliverable")["kind"], "work")

    def test_points_come_from_the_words(self):
        self.rfp()
        n = self.row("Functional fit")["n"]
        self.assertIn("35 isn't in the words", self.put({"n": n, "points": 35}, ok=False))
        self.put({"n": n, "points": 30})
        self.assertIn("together 30 points", self.run_("bid", self.job_))


class Deciding(Bid):
    def ready(self):
        self.rfp("--due", "2027-01-29", "--ask-by", "2027-01-08")
        self.library()
        self.soc, self.cyber = self.row("SOC 2 Type II")["n"], self.row("Cyber liability")["n"]
        self.put({"n": self.soc, "meets": "no", "need": "The next report is due in March"}, {"n": self.cyber, "meets": "partly", "from": ["A2"], "need": "Raise cover from $5,000,000", "owner": "Dana Reyes", "ask": "Is $5,000,000 of cyber cover acceptable?"}, {"n": self.row("Functional fit")["n"], "points": 30})

    def test_facts_before_advice(self):
        self.ready()
        out = self.run_("bid", self.job_)
        for x in ("due 2027-01-29, 36 days left", "by 2027-01-08, 15 days left", "MUSTS WE DON'T MEET: 1", "MUSTS WE MEET IN PART: 1", "Is $5,000,000 of cyber cover acceptable?", "NOT DECIDED"):
            self.assertIn(x, out)

    def test_no_chance_of_winning(self):
        self.ready()
        for x in ("We have a 60% chance of winning, see #1", "Our win probability is high (#1)", "We are likely to win #1"):
            self.assertIn("nobody can know", self.advise(say="no bid", why=[x], ok=False))
        self.assertIn("point at rows", self.advise(say="no bid", why=["It is a lot of work"], ok=False))
        self.assertIn("no row #9999", self.advise(say="no bid", why=["See #9999"], ok=False))
        self.assertIn("can put us out", self.advise(say="bid", why=[f"Only #{self.cyber} is short"], ok=False))
        out = self.advise(say="bid if", why=[f"#{self.soc} asks for a report we don't have until March"], ask=["Would a bridge letter do?"])
        self.assertIn("CLAUDE'S RECOMMENDATION, 2026-12-24: bid if", out)
        self.assertIn("Would a bridge letter do?", out)
        self.put({"n": self.soc, "meets": "yes", "from": ["A1"]})
        self.assertIn("THE FACTS HAVE CHANGED", self.run_("bid", self.job_))

    def test_a_person_decides(self):
        self.ready()
        self.assertIn("a person decides", self.run_("bid", self.job_, "--decide", "bid", "--by", "Claude", "--why", "x", ok=False))
        self.assertIn("say why", self.run_("bid", self.job_, "--decide", "bid", "--by", "Sam Ortiz", ok=False))
        self.run_("bid", self.job_, "--decide", "no", "--by", "Sam Ortiz", "--why", "No SOC 2 report in time")
        self.run_("bid", self.job_, "--decide", "bid", "--by", "Sam Ortiz", "--why", "They accept a bridge letter")
        D = self.B()["decisions"]
        self.assertEqual([(d["what"], d["by"], d["on"]) for d in D], [("no", "Sam Ortiz", "2026-12-24"), ("bid", "Sam Ortiz", "2026-12-24")])
        self.assertIn("decided to bid (Sam Ortiz, 2026-12-24)", self.run_("status", self.job_))

    def test_the_page(self):
        self.ready()
        self.put({"n": self.row("Late proposals")["n"], "note": "<script>alert(1)</script>"})
        self.advise(say="no bid", why=[f"#{self.soc} is a gate"])
        self.run_("bid", self.job_, "--decide", "no", "--by", "Sam Ortiz", "--why", "Not in time")
        with open(os.path.join(self.d, "jobs", self.job_, "bid.html"), encoding="utf-8") as f:
            h = f.read()
        self.assertNotIn("<script>alert", h)
        for x in ("Musts we don't meet", "Don’t bid", "Sam Ortiz, December 24, 2026", "Cyber liability | $10,000,000 per claim", f'href="#r{self.soc}"'):
            self.assertIn(x, h)
        self.assertNotRegex(h, r'(?:src|href)="?http')

    def test_joins_the_questionnaire(self):
        self.ready()
        q = self.temp("q.json", json.dumps([{"id": "1", "q": "All personal information must be encrypted in transit and at rest."}, {"id": "2", "q": "What cyber cover do you carry?"}]))
        out = self.run_("open", q, "--customer", "Marlow County")
        self.assertIn(f"Opened {self.job_}", out)
        self.assertIn("nobody has decided to bid yet", out)
        self.assertEqual(A.job(self.book(), self.job_)[1]["due"], "2027-01-29")
        enc = self.row("encrypted in transit")["n"]
        self.put({"n": enc, "owner": "Priya Nair"}, {"n": self.cyber, "q": 2})
        self.assertIn(f"#{enc}", self.run_("status", self.job_))
        self.run_("add", "--q", "Is data encrypted?", "--a", "Personal information is encrypted in transit and at rest.", "--by", "Priya Nair")
        self.fill(self.job_, {"n": 1, "answer": "Personal information is encrypted in transit and at rest.", "from": ["A4"]})
        self.assertIn("question 1 (drafted)", self.run_("matrix", self.job_, "--only", enc))
        self.run_("approve", self.job_, "1", "--by", "Sam Ortiz")
        self.assertIn("question 1 (approved)", self.run_("matrix", self.job_, "--only", enc))
        self.assertIn("1 of 3 musts covered", self.run_("export", self.job_, "--out", os.path.join(self.t, "o.docx")))
        self.assertIn("already a questionnaire", self.run_("open", q, "--customer", "Marlow County", "--name", self.job_, ok=False))


class Excel(Bid):
    def out_and_back(self, change, ok=True, meanwhile=None):
        x = os.path.join(self.t, "m.xlsx")
        self.run_("matrix", self.job_, "--out", x)
        f = A.files.read(x)
        s = f.sheets[0]
        at = {s.get(r, 1): r for r in range(5, s.size()[0] + 1)}
        with open(x, "wb") as h:
            h.write(f.write({("Matrix", at[str(n)], c): v for (n, c), v in change.items()}))
        if meanwhile:
            meanwhile()
        return self.run_("matrix", self.job_, "--back", x, "--by", "Dana Reyes", ok=ok)

    def setUp(self):
        super().setUp()
        self.rfp()
        self.library()
        self.soc, self.cyber, self.late = (self.row(w)["n"] for w in ("SOC 2 Type II", "Cyber liability", "Late proposals"))
        self.put({"n": [self.soc, self.cyber, self.late]})

    def test_a_colleague_fills_it_in(self):
        out = self.out_and_back({(self.soc, 7): "Yes", (self.cyber, 7): "Partly", (self.cyber, 8): "A2", (self.cyber, 10): "Ask the broker", (self.late, 12): "Cover letter"})
        self.assertIn("3 rows changed by Dana Reyes", out)
        self.assertEqual((self.row("SOC 2 Type II")["by"], self.row("Cyber liability")["from"], self.row("Late proposals")["where"]), ("Dana Reyes", ["A2"], "Cover letter"))
        self.assertIn("0 rows changed", self.out_and_back({}))

    def test_what_is_not_taken_in(self):
        out = self.out_and_back({(self.soc, 7): "Yes", (self.soc, 8): "our audit report", (self.cyber, 4): "Cyber liability | $1,000,000 per claim", (self.late, 9): "Sam"}, ok=False)
        self.assertIn("isn't a number from the library", out)
        self.assertIn("can't be matched", out)
        self.assertIn("1 row changed", out)
        self.assertEqual(self.row("SOC 2 Type II")["meets"], "unknown")

    def test_two_people_at_once(self):
        out = self.out_and_back({(self.late, 9): "Dana Reyes"}, ok=False, meanwhile=lambda: self.put({"n": self.late, "owner": "Sam Ortiz"}, {"n": self.soc, "owner": "Priya Nair"}))
        self.assertIn("changed to \"Sam Ortiz\" since", out)
        self.assertEqual(self.row("SOC 2 Type II")["owner"], "Priya Nair")


if __name__ == "__main__":
    import unittest
    unittest.main()
