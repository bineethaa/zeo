from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "MediGenie_Implementation_Roadmap_and_Completion_Log.docx"

BLUE = "0F4C5C"
TEAL = "0EA5A4"
LIGHT = "EAF7F6"
GRAY = "F2F4F7"
INK = RGBColor(15, 76, 92)

def shade(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)

def margins(cell):
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for edge, value in (("top", 90), ("bottom", 90), ("start", 120), ("end", 120)):
        node = tc_mar.find(qn(f"w:{edge}"))
        if node is None:
            node = OxmlElement(f"w:{edge}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value)); node.set(qn("w:type"), "dxa")

def set_cell_width(cell, width):
    cell.width = Inches(width)
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_w = tc_pr.find(qn("w:tcW"))
    tc_w.set(qn("w:w"), str(round(width * 1440)))
    tc_w.set(qn("w:type"), "dxa")

def bullet(doc, text):
    p = doc.add_paragraph(style="List Bullet")
    p.add_run(text)
    return p

doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Inches(8.5), Inches(11)
sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Inches(1)
sec.header_distance = sec.footer_distance = Inches(0.492)

styles = doc.styles
normal = styles["Normal"]
normal.font.name = "Calibri"; normal.font.size = Pt(11); normal.font.color.rgb = RGBColor(31, 41, 55)
normal.paragraph_format.space_after = Pt(6); normal.paragraph_format.line_spacing = 1.25
for name, size, color, before, after in (("Heading 1",16,TEAL,18,10),("Heading 2",13,BLUE,14,7),("Heading 3",12,BLUE,10,5)):
    st = styles[name]; st.font.name="Calibri"; st.font.size=Pt(size); st.font.bold=True; st.font.color.rgb=RGBColor.from_string(color)
    st.paragraph_format.space_before=Pt(before); st.paragraph_format.space_after=Pt(after)
lb = styles["List Bullet"]; lb.font.name="Calibri"; lb.font.size=Pt(11); lb.paragraph_format.left_indent=Inches(.375); lb.paragraph_format.first_line_indent=Inches(-.188); lb.paragraph_format.space_after=Pt(4); lb.paragraph_format.line_spacing=1.25

header = sec.header.paragraphs[0]
header.text = "MEDIGENIE | DELIVERY ROADMAP"
header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
header.runs[0].font.name="Calibri"; header.runs[0].font.size=Pt(8); header.runs[0].font.color.rgb=RGBColor(100,116,139)
footer = sec.footer.paragraphs[0]
footer.text = "Controlled working document | Updated 13 August 2026"
footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
footer.runs[0].font.name="Calibri"; footer.runs[0].font.size=Pt(8); footer.runs[0].font.color.rgb=RGBColor(100,116,139)

p=doc.add_paragraph(); p.paragraph_format.space_after=Pt(4)
r=p.add_run("DELIVERY ROADMAP"); r.bold=True; r.font.size=Pt(10); r.font.color.rgb=RGBColor.from_string(TEAL)
p=doc.add_paragraph(); p.paragraph_format.space_after=Pt(8)
r=p.add_run("MediGenie Implementation Roadmap\nand Completion Log"); r.bold=True; r.font.size=Pt(27); r.font.color.rgb=INK
p=doc.add_paragraph("A controlled, phase-gated plan for resolving verified product gaps, deploying the platform, and deferring Pharmacy/POS until after production deployment.")
p.paragraph_format.space_after=Pt(18); p.runs[0].font.size=Pt(12); p.runs[0].font.color.rgb=RGBColor(71,85,105)

t=doc.add_table(rows=3, cols=2); t.alignment=WD_TABLE_ALIGNMENT.LEFT; t.autofit=False
for row,(a,b) in zip(t.rows,[("Owner","MediGenie product and engineering"),("Delivery model","One phase at a time; independent QA required"),("Current phase","Phases 1-9 complete; Pharmacy/POS awaits explicit start")]):
    set_cell_width(row.cells[0],1.55); set_cell_width(row.cells[1],4.95)
    for c in row.cells: margins(c); c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
    shade(row.cells[0],LIGHT); row.cells[0].text=a; row.cells[1].text=b
    row.cells[0].paragraphs[0].runs[0].bold=True; row.cells[0].paragraphs[0].runs[0].font.color.rgb=INK

doc.add_heading("Delivery governance", level=1)
doc.add_paragraph("A phase is complete only after implementation, independent QA, regression testing, documentation, and local Docker verification pass. The next phase does not begin until the current phase is marked Complete in the repository completion log.")
for x in ["Developer and tester are assigned separately.","Every defect found during QA is corrected and retested inside the same phase.","Security and tenant isolation are mandatory acceptance checks.","Pharmacy/POS begins only after Phase 8 and successful server deployment."]: bullet(doc,x)

phases=[
("1","Permission and navigation synchronization","Complete","Effective permissions are synchronized across navigation, routes, actions and critical clinical APIs."),
("2","Clinic Admin operational completeness","Complete","Encounter, appointment and schedule workflows passed independent QA 9/9."),
("3","Onboarding and scheduling","Complete","Exact onboarding actions and timezone-correct slots passed independent QA 11/11."),
("4","Multi-clinic identity and global Patient 360","Complete","Multi-clinic identity and audited aggregated Patient 360 passed QA 15/15."),
("5","Clinic approval and activation","Complete","Governed application and secure activation passed independent QA 18/18."),
("6","Platform billing and recurring invoicing","Complete","Platform billing and recurring issuance passed independent QA 22/22."),
("7","Super Admin dashboard redesign","Complete","Authoritative aggregate dashboard passed cumulative QA 27/27."),
("8","Online consultations","Complete","Secure online consultations passed focused 5/5 and cumulative 32/32 QA."),
("9","Server deployment","Complete","Live production deployment independently accepted with restore and rollback evidence."),
("10","Pharmacy and POS","Ready to plan","Deployment prerequisite satisfied; begin only on explicit request."),
]
doc.add_heading("Master phase register", level=1)
tbl=doc.add_table(rows=1, cols=4); tbl.alignment=WD_TABLE_ALIGNMENT.LEFT; tbl.autofit=False
widths=[.55,2.25,1.0,2.7]
for i,(h,w) in enumerate(zip(["#","Module","Status","Outcome"],widths)):
    set_cell_width(tbl.rows[0].cells[i],w); shade(tbl.rows[0].cells[i],BLUE); margins(tbl.rows[0].cells[i]); tbl.rows[0].cells[i].text=h
    for rr in tbl.rows[0].cells[i].paragraphs[0].runs: rr.bold=True; rr.font.color.rgb=RGBColor(255,255,255)
for no,name,status,outcome in phases:
    cells=tbl.add_row().cells
    for i,(val,w) in enumerate(zip([no,name,status,outcome],widths)):
        set_cell_width(cells[i],w); margins(cells[i]); cells[i].vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER; cells[i].text=val
    if status in ("In progress","Deferred"): shade(cells[2],"FFF4D6")

details={
"Phase 1 - Permission and navigation synchronization":["Support cloned/custom clinic roles.","Show Encounters when encounters.view is granted.","Remove static navigation and inappropriate role-only assumptions.","Refresh permissions after role changes.","Prove direct URLs cannot bypass permission checks and cross-clinic access remains denied."],
"Phase 2 - Clinic Admin operational completeness":["Add complete encounter list/detail navigation.","Add Clinic Admin appointment creation.","Define encounter read, edit and amendment privileges.","Verify doctor creation and working-hours persistence."],
"Phase 3 - Onboarding and scheduling":["Route checklist steps to exact create/edit screens.","Keep completed steps reviewable and expose errors.","Add clinic timezone configuration and schedule preview.","Verify public slots against configured timezones."],
"Phase 4 - Multi-clinic identity and global Patient 360":["Introduce user-clinic memberships and migrate existing relationships.","Add clinic column/filter to Platform Users.","Aggregate patient history for Super Admin while preserving clinic isolation."],
"Phase 5 - Clinic approval and activation":["Create submitted, review, information-required, approved, rejected, payment-pending and active states.","Add Super Admin review inbox and notifications.","Issue secure activation only after approval."],
"Phase 6 - Platform billing and recurring invoicing":["Record and approve initial clinic payments.","Separate subscription, setup, maintenance, consultation, add-on, credit and adjustment invoices.","Generate monthly/yearly invoices idempotently with reminders, refunds and overdue handling."],
"Phase 7 - Super Admin dashboard redesign":["Use revenue, clinics, patients, users, receptionists, AI usage and appointments as primary metrics.","Provide one selectable trend chart with periods and comparison.","Retain a compact renewals/risk panel."],
"Phase 8 - Online consultations":["Support in-person, online and hybrid services.","Secure meeting-link visibility and time-window access.","Add role-aware share/join actions, reminders and audit events."],
"Phase 9 - Server deployment":["Back up and migrate the database.","Configure secrets, TLS, storage, workers, monitoring and backups.","Pass smoke, security, billing, upload, tenant and rollback checks."],
"Phase 10 - Pharmacy and POS (deferred)":["Product/formulary master and import.","Location stock, suppliers, batches, expiry and immutable stock ledger.","Prescription dispensing, pharmacist role, POS, payments, returns and reporting."]}
for heading,items in details.items():
    doc.add_heading(heading, level=1)
    for item in items: bullet(doc,item)

doc.add_heading("Universal completion gate", level=1)
for x in ["Implementer self-test and independent QA review","Focused automated tests and relevant regression suite","Frontend production build and backend startup verification","Local Docker health check","Security and tenant-isolation verification","Completion-log update with files, migrations, results, defects and limitations","No unresolved release-blocking defect in phase scope"]: bullet(doc,x)

doc.add_heading("Completion activity log", level=1)
for x in ["13 Aug 2026 - Requirements and acceptance gate documented.","13 Aug 2026 - Development and independent QA agents assigned.","13 Aug 2026 - Initial QA rejected cross-tenant encounter linkage and stale-session permissions.","13 Aug 2026 - Both blockers corrected and independently retested.","Final status - Complete; independent QA 20/20, production build passed, Docker healthy."]: bullet(doc,x)
for x in ["Phase 2 - Clinic Admin operations accepted after 9/9 independent tests.","Phase 2 QA findings corrected: India-local appointment minimum and isolated schedule restoration.","Phase 3 - Onboarding and scheduling opened after Phase 2 acceptance."]: bullet(doc,x)
for x in ["Phase 3 - Onboarding and scheduling accepted after 11/11 independent tests.","Phase 3 verified IANA timezone persistence and one-time clinic-local to UTC conversion.","Phase 4 - Multi-clinic identity and global Patient 360 opened after Phase 3 acceptance."]: bullet(doc,x)
for x in ["Phase 4 - Multi-clinic identity and global Patient 360 accepted after 15/15 independent tests.","Phase 4 rejected contact-only PHI merging and verified tenant-safe search/audited aggregation.","Phase 5 - Clinic approval and activation opened after Phase 4 acceptance."]: bullet(doc,x)
for x in ["Phase 5 - Clinic approval and activation accepted after 18/18 independent tests.","Phase 5 corrected partial-provisioning, lifecycle-history and activation atomicity defects.","Phase 6 - Platform billing and recurring invoicing opened after Phase 5 acceptance."]: bullet(doc,x)
for x in ["Phase 6 - Platform billing accepted after 22/22 independent tests and a 24/24 broader gate.","Phase 6 corrected refund accounting, calendar proration, clinic validation, refund idempotency and persistent UI errors.","Phase 7 - Super Admin dashboard redesign opened after Phase 6 acceptance."]: bullet(doc,x)
for x in ["Phase 7 - Super Admin dashboard accepted after focused 3/3 and cumulative 27/27 tests.","Phase 7 corrected count-trend database evaluation and verified all seven metrics/four periods.","Phase 8 - Online consultations opened after Phase 7 acceptance."]: bullet(doc,x)
for x in ["Phase 8 - Online consultations accepted after focused 5/5 and cumulative 32/32 tests.","Phase 8 corrected revocation, role UI, accessibility and deterministic lifecycle coverage.","Phase 9 - Server deployment opened with consultation secret encryption as a mandatory blocker."]: bullet(doc,x)
for x in ["Phase 9 - Local readiness passed 7/7 focused and 39/39 cumulative tests.","Phase 9 - Live production deployment accepted after pre/post restore verification, security smoke tests and zero reconciliation drift.","Pharmacy/POS prerequisite is satisfied and awaits an explicit start instruction."]: bullet(doc,x)

for table in doc.tables:
    table.autofit=False
    tblPr=table._tbl.tblPr
    tblW=tblPr.find(qn("w:tblW"))
    if tblW is None: tblW=OxmlElement("w:tblW"); tblPr.append(tblW)
    tblW.set(qn("w:w"),"9360"); tblW.set(qn("w:type"),"dxa")

doc.save(OUT)
print(OUT)
