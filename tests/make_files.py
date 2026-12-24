"""Makes the example questionnaires in tests/files. Needs openpyxl and python-docx; the tests themselves don't."""
import datetime, os
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.formatting.rule import CellIsRule
from openpyxl.workbook.defined_name import DefinedName
import docx
from docx.shared import Pt, RGBColor

H = os.path.join(os.path.dirname(os.path.abspath(__file__)), "files")
os.makedirs(H, exist_ok=True)
wrap = Alignment(wrap_text=True, vertical="top")
edge = Border(*[Side(style="thin", color="999999")] * 4)

PAST = [
    ("Access control", None, None),
    ("Do you enforce multi-factor authentication for all employees?", "Yes", "Multi-factor authentication is required for every employee on every system, through Okta."),
    ("Do you support single sign-on for customers?", "Yes", "SAML 2.0 single sign-on is included on every plan. SCIM provisioning is available on Enterprise."),
    ("How often do you review user access rights?", "Yes", "Access rights are reviewed every quarter by each system owner."),
    ("Data protection", None, None),
    ("Is customer data encrypted at rest?", "Yes", "All customer data is encrypted at rest with AES-256, using keys managed in AWS KMS."),
    ("Is customer data encrypted in transit?", "Yes", "All traffic uses TLS 1.2 or higher."),
    ("Do you store customer data outside the United States?", "No", "All customer data is stored in the United States, in AWS us-east-1 and us-west-2."),
    ("Do you delete customer data on termination?", "Yes", "Harborline Freight Lines' data is deleted within 30 days of termination, and backups expire within 90 days."),
    ("Resilience", None, None),
    ("What are your recovery time and recovery point objectives?", "Yes", "Our recovery time objective is 4 hours and our recovery point objective is 1 hour."),
    ("Do you perform annual penetration testing by a third party?", "Yes", "An independent firm tests the product every year. The last test finished in March 2026 with no high-severity findings open."),
    ("Do you hold cyber insurance?", "Yes", "We carry $5,000,000 of cyber liability coverage."),
]


def past():
    wb = Workbook()
    ws = wb.active
    ws.title = "Security"
    ws.append(["Harborline Freight Lines vendor security review"])
    ws.append([])
    ws.append(["#", "Question", "Yes/No", "Vendor comments"])
    n = 0
    for q, p, a in PAST:
        if p is None:
            ws.append([None, q])
        else:
            n += 1
            ws.append([n, q, p, a])
    wb.save(f"{H}/past.xlsx")


def new():
    wb = Workbook()
    cover = wb.active
    cover.title = "Instructions"
    cover["A1"] = "Meridian Health Partners: third-party risk assessment"
    cover["A3"] = "Please answer every question on the next tab. Do not change the format of this workbook."
    ws = wb.create_sheet("Assessment")
    ws["A1"] = "Third-party risk assessment"
    ws["A1"].font = Font(bold=True, size=16, color="FFFFFF")
    ws["A1"].fill = PatternFill("solid", fgColor="1F3864")
    ws.merge_cells("A1:F1")
    heads = ["Ref", "Control question", "Response", "Vendor explanation", "Evidence link", "Meridian internal score"]
    for c, h in enumerate(heads, 1):
        x = ws.cell(4, c, h)
        x.font, x.fill, x.border = Font(bold=True), PatternFill("solid", fgColor="D9E2F3"), edge
    Q = [
        ("1", "Identity and access", None),
        ("1.1", "Do you enforce multi-factor authentication for all employees?", 1),
        ("1.2", "Is single sign-on via SAML available to our users?", 1),
        ("1.3", "How frequently are user access rights reviewed?", 1),
        ("2", "Data", None),
        ("2.1", "Is customer data encrypted at rest?", 1),
        ("2.2", "Do you store customer data within the United States?", 1),
        ("2.3", "Will any customer data be stored or processed outside the United States?", 1),
        ("2.4", "Describe how our data is deleted when the contract ends. (Max 200 characters)", 1),
        ("3", "Assurance", None),
        ("3.1", "Are you HITRUST certified?", 1),
        ("3.2", "Do you have a current SOC 2 Type II report?", 1),
        ("3.3", "Will you notify us of a security breach within 24 hours?", 1),
        ("3.4", "Do you perform annual penetration testing by a third party?", 1),
    ]
    r = 5
    for ref, q, k in Q:
        ws.cell(r, 1, ref)
        ws.cell(r, 2, q).alignment = wrap
        if k is None:
            ws.cell(r, 2).font = Font(bold=True)
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
        else:
            for c in range(1, 7):
                ws.cell(r, c).border = edge
                ws.cell(r, c).alignment = wrap
            ws.cell(r, 6, f'=IF(C{r}="Yes",1,0)')
        r += 1
    ws.cell(r + 1, 5, "Total")
    ws.cell(r + 1, 6, f"=SUM(F5:F{r - 1})")
    lists = wb.create_sheet("Lists")
    for i, v in enumerate(["Yes", "No", "Partial", "N/A"], 1):
        lists.cell(i, 1, v)
    lists.sheet_state = "hidden"
    wb.defined_names["Choices"] = DefinedName("Choices", attr_text="Lists!$A$1:$A$4")
    dv = DataValidation(type="list", formula1="Choices", allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"C5:C{r - 1}")
    ws.conditional_formatting.add(f"C5:C{r}", CellIsRule(operator="equal", formula=['"No"'], fill=PatternFill("solid", bgColor="FFC7CE")))
    for c, w in zip("ABCDEF", (6, 48, 12, 60, 20, 12)):
        ws.column_dimensions[c].width = w
    ws.freeze_panes = "A5"
    wb.save(f"{H}/new.xlsx")


def word():
    d = docx.Document()
    d.add_heading("Request for proposal: field scheduling software", 0)
    d.add_heading("1. About you", 1)
    d.add_paragraph("Bidders must answer in the space given.")
    p = d.add_paragraph()
    x = p.add_run("1.1 Describe your company and the customers you serve.")
    x.bold, x.font.size, x.font.name = True, Pt(12), "Georgia"
    d.add_paragraph("")
    d.add_paragraph("1.2 How long does implementation take?")
    r = d.add_paragraph().add_run("[Enter response here]")
    r.font.color.rgb = RGBColor(0x80, 0x80, 0x80)
    d.add_heading("2. Security", 1)
    t = d.add_table(1, 3)
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, ("No.", "Requirement", "Supplier response")):
        c.text = h
    for n, q in enumerate(["Is customer data encrypted at rest?", "Do you enforce multi-factor authentication for all employees?", "State your recovery time objective."], 1):
        c = t.add_row().cells
        c[0].text, c[1].text = f"2.{n}", q
    d.add_paragraph("Proposals are due by 5 pm on January 15, 2027.")
    d.save(f"{H}/rfp.docx")


def layouts():
    """Shaped like the forms people really get: HECVAT, CAIQ, a public ERP matrix, SIG Lite. Only the shapes, not the texts."""
    DV = DataValidation

    def dv(s, f, a):
        d = DV(type="list", formula1=f)
        s.add_data_validation(d)
        for x in a.split():
            d.add(x)

    # HECVAT-like: header row per section carrying the section name
    w=Workbook();s=w.active;s.title='Campus - Full'
    s['A1']='Campus vendor review (made up)';s['A3']='Date Completed';s['C3']='mm/dd/yyyy'
    r=5
    for sec,ids in {'Company Overview':['COMP-01 Describe who owns your company and how long it has traded.','COMP-02 Has the product gone down without warning in the last year?'],'Documentation':['DOCU-01 Have you undergone a SSAE 18/SOC 2 audit?','DOCU-02 Have you completed the CSA CAIQ?']}.items():
        for c,v in enumerate([sec,None,'Vendor Answers','Additional Information','Guidance','Analyst Notes'],1): s.cell(r,c,v)
        r+=1
        for q in ids:
            a,b=q.split(' ',1);s.cell(r,1,a);s.cell(r,2,b);s.cell(r,5,'Include dates and links to supporting documents.');r+=1
    dv(s,'"Yes,No"','C7 C9 C10');w.save(f'{H}/hecvat.xlsx')
    # CAIQ-like
    w=Workbook();s=w.active;s.title='Cloud';s['A1']='Cloud controls questionnaire (made up)'
    s.append(['Question ID','Question','CSP CAIQ Answer','SSRM Control Ownership','CSP Implementation Description (Optional/Recommended)','CSC Responsibilities (Optional/Recommended)','CCM Control ID','CCM Control Specification','CCM Control Title','CCM Domain Title'])
    for i in range(1,7): s.append([f'A&A-0{i}.1','Do you have a written plan for auditing your own controls?' if i%2 else 'Does an outside auditor check the controls every year?',None,None,None,None,f'A&A-0{i}','Write the plan down, keep it current and check that people follow it','Audit','Audit & Assurance'])
    dv(s,'"Yes,No,NA"','C3:C8');dv(s,'"CSP-owned,CSC-owned,Shared CSP and CSC"','D3:D8');w.save(f'{H}/caiq.xlsx')
    # ERP matrix
    w=Workbook();s=w.active;s.title='GL'
    for x in [['Functional requirements'],[None],['Req #','Functional Requirement','Priority','Vendor Response Code','Comments'],['General',None],['GL.1','Ability to post journal entries by batch','H'],['GL.2','System has the ability to drill down from summary to detail','M'],['Reporting',None],['GL.3','Export to Excel','H']]: s.append(x)
    w.save(f'{H}/erp.xlsx')
    # SIG lite like
    w=Workbook();s=w.active;s.title='Lite'
    for x in [['Short vendor form (made up)'],['Ques Num','Question/Request','Response','Additional Information','Category'],['A.1','Does someone own the list of company risks?',None,None,'Risk'],['A.2','Vendor name and headquarters address',None,None,'Risk']]: s.append(x)
    w.save(f'{H}/sig.xlsx')




def lookup():
    """The way the real HECVAT is built: questions by formula from a hidden sheet, with no saved results."""
    w = Workbook()
    s = w.active
    s.title = "Organization"
    s["A1"] = "Solution provider response"
    s["C2"] = "Answer"
    d = w.create_sheet("Data")
    d.sheet_state = "hidden"
    for x in (["GNRL-01", "Solution provider name"], ["GNRL-02", "Country"], ["DOCU-01", "Do you have a SOC 2 report?"], ["DOCU-02", "Do you have a privacy notice?"], ["DRPL-01", "Is there a disaster recovery plan?"], ["DOCU", "Documentation"], ["DRPL", "Recovery"]):
        d.append(x)
    q = lambda r: f'=VLOOKUP($A{r},Data!$A$1:$B$9,2,0)&""'
    head = lambda r: [f"=VLOOKUP(LEFT($A{r + 1},4),Data!$A$1:$B$9,2,0)", None, "Answer", "Additional Information", "Guidance", "Analyst Notes"]
    rows = {3: ["GNRL-01", q(3), "Tidewell Inc"], 4: ["GNRL-02", q(4), "=Data!B99"], 5: head(5), 6: ["DOCU-01", q(6), "n/a", "The institution hosts it."], 7: ["DOCU-02", q(7), "Yes", "Same as DOCU-01"], 8: head(8), 9: ["DRPL-01", q(9), "Yes", "Tested every year."]}
    for r, x in rows.items():
        for c, v in enumerate(x, 1):
            s.cell(r, c, v)
    t = w.create_sheet("Institution Evaluation")
    t.append(["#", "Question", "Answer"])
    t.append([1, "Does the vendor pass?", None])
    w.save(f"{H}/lookup.xlsx")


def controls():
    """A Word form with real checkboxes and dropdowns, and with plain box characters."""
    from docx.oxml import parse_xml
    NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"'
    box = lambda t: (f'<w:sdt {NS}><w:sdtPr><w14:checkbox><w14:checked w14:val="0"/><w14:checkedState w14:val="2612" w14:font="MS Gothic"/><w14:uncheckedState w14:val="2610" w14:font="MS Gothic"/></w14:checkbox></w:sdtPr><w:sdtContent><w:r><w:t>\u2610</w:t></w:r></w:sdtContent></w:sdt>', f'<w:r {NS}><w:t xml:space="preserve"> {t}  </w:t></w:r>')
    menu = f'<w:sdt {NS}><w:sdtPr><w:showingPlcHdr/><w:dropDownList><w:listItem w:displayText="Choose an item." w:value=""/><w:listItem w:displayText="Fully meets" w:value="1"/><w:listItem w:displayText="Does not meet" w:value="2"/></w:dropDownList></w:sdtPr><w:sdtContent><w:r><w:rPr><w:rStyle w:val="PlaceholderText"/></w:rPr><w:t>Choose an item.</w:t></w:r></w:sdtContent></w:sdt>'

    def boxes(p, *labels):
        for x in labels:
            for y in box(x):
                p._p.append(parse_xml(y))

    d = docx.Document()
    d.add_heading("Supplier form", 0)
    t = d.add_table(1, 3)
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, ("Question", "Compliance", "Comments")):
        c.text = h
    c = t.add_row().cells
    c[0].text = "Is customer data encrypted at rest?"
    boxes(c[1].paragraphs[0], "Yes", "No", "N/A")
    c = t.add_row().cells
    c[0].text = "Do you support single sign-on for customers?"
    c[1].paragraphs[0]._p.append(parse_xml(menu))
    d.add_paragraph("Do you hold cyber insurance?")
    boxes(d.add_paragraph(), "Yes", "No")
    d.add_paragraph("If yes, state the amount.")
    d.add_paragraph("Is customer data encrypted in transit? \u2610 Yes \u2610 No")
    d.add_paragraph("Do you perform annual penetration testing by a third party?")
    p = d.add_paragraph()
    for x in ("Yes", "No"):
        for y in ('<w:fldChar w:fldCharType="begin"><w:ffData><w:name w:val="C"/><w:enabled/><w:checkBox><w:sizeAuto/><w:default w:val="0"/></w:checkBox></w:ffData></w:fldChar>', '<w:instrText xml:space="preserve"> FORMCHECKBOX </w:instrText>', '<w:fldChar w:fldCharType="separate"/>', '<w:fldChar w:fldCharType="end"/>', f'<w:t xml:space="preserve"> {x}  </w:t>'):
            p._p.append(parse_xml(f"<w:r {NS}>{y}</w:r>"))
    d.save(f"{H}/controls.docx")


def crosses():
    """A column for Yes, one for No, one for N/A, under a merged heading, with an X to put in one of them."""
    w = Workbook()
    s = w.active
    s.title = "Assessment"
    s.append(["No.", "Group", "Control questions", "Your answers", None, None, "Notes", "Framework mapping"])
    s.append([None, None, None, "Yes", "No", "Not Applicable", None, "ISO 27001"])
    s.merge_cells("D1:F1")
    for i, q in enumerate(["Is customer data encrypted at rest?", "Do you support single sign-on for customers?", "Do you hold cyber insurance?", "Do you share data with advertisers?"], 1):
        s.append([f"C-{i}", "G-1", q, None, None, None, None, "A.10"])
    s["D6"] = "x"
    s.merge_cells("G4:G5")
    w.save(f"{H}/crosses.xlsx")
    d = docx.Document()
    t = d.add_table(1, 4)
    for c, h in zip(t.rows[0].cells, ("Question", "Yes", "No", "Comments")):
        c.text = h
    for q in ("Is customer data encrypted at rest?", "Do you hold cyber insurance?"):
        c = t.add_row().cells
        c[0].text, c[1].text, c[2].text = q, "\u2610", "\u2610"
    t = d.add_table(1, 2)
    for c, h in zip(t.rows[0].cells, ("Question", "Answer")):
        c.text = h
    for q in ("Vendor name", "Address", "Website", "What does your service do?"):
        t.add_row().cells[0].text = q
    d.save(f"{H}/crosses.docx")


def exports():
    """Shaped like a Loopio library backup (answers, no dates) and its library report (dates, no answers)."""
    w = Workbook()
    s = w.active
    s.append(["Stack", "Category", "Sub-Category", "Question", "Alternate Questions", "Answer", "Compliance", "Tags", "Alert"])
    s.append(["Security", "Data", "Encryption", "Is data encrypted at rest?", "Do you encrypt stored data?\nAre databases encrypted?", "<p>Yes, with <strong>AES-256</strong>.</p><ul><li>Databases</li><li>Backups &amp; logs</li></ul>", "Yes", "encryption, aes", None])
    s.append(["Security", "Data", "Backups", "How often are backups taken?", None, "Every 6 hours, kept for 35 days.", None, "backup", "Not for customers in the EU"])
    s.append(["Company", None, None, "How many people work for you?", None, "We have 210 staff and would love to work with [Customer Name].", None, None, None])
    s.append(["Company", None, None, "How many people work for you?", None, "We have 180 staff.", None, None, None])
    s.append(["Company", None, None, "Where is your office?", None, None, None, None, None])
    w.save(f"{H}/library backup.xlsx")
    w = Workbook()
    s = w.active
    s.append(["Entry ID", "Question", "Stack", "Category", "Freshness Score", "Entry Owner", "Latest Reviewer", "Latest Review Date", "Next Review Cycle", "Created Date"])
    s.append([11, "Is data encrypted at rest?", "Security", "Data", 90, "Priya Nair", "Priya Nair", datetime.datetime(2026, 9, 1), datetime.datetime(2027, 3, 1), datetime.datetime(2020, 1, 1)])
    s.append([12, "How often are backups taken?", "Security", "Data", 20, "Lee Park", None, None, None, datetime.datetime(2023, 2, 1)])
    w.save(f"{H}/library report.xlsx")


past(), new(), word(), layouts(), lookup(), controls(), crosses(), exports()
