from pathlib import Path
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "MediGenie_Account_Independent_Handoff.docx"

BLUE = "1F4E78"
LIGHT = "E8EEF5"
GRAY = "F2F4F7"
INK = RGBColor(31, 49, 67)

def shade(cell, color):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = tcPr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tcPr.append(shd)
    shd.set(qn("w:fill"), color)

def cell_width(cell, dxa):
    tcPr = cell._tc.get_or_add_tcPr()
    tcW = tcPr.find(qn("w:tcW"))
    if tcW is None:
        tcW = OxmlElement("w:tcW")
        tcPr.append(tcW)
    tcW.set(qn("w:w"), str(dxa)); tcW.set(qn("w:type"), "dxa")

def margins(cell):
    tc = cell._tc.get_or_add_tcPr()
    node = tc.find(qn("w:tcMar"))
    if node is None:
        node = OxmlElement("w:tcMar"); tc.append(node)
    for tag, value in (("top", 80), ("bottom", 80), ("start", 120), ("end", 120)):
        x = node.find(qn(f"w:{tag}"))
        if x is None: x = OxmlElement(f"w:{tag}"); node.append(x)
        x.set(qn("w:w"), str(value)); x.set(qn("w:type"), "dxa")

def set_table_geometry(table, widths):
    table.autofit = False
    pr = table._tbl.tblPr
    tw = pr.find(qn("w:tblW"))
    if tw is None: tw = OxmlElement("w:tblW"); pr.append(tw)
    tw.set(qn("w:w"), "9360"); tw.set(qn("w:type"), "dxa")
    ind = pr.find(qn("w:tblInd"))
    if ind is None: ind = OxmlElement("w:tblInd"); pr.append(ind)
    ind.set(qn("w:w"), "120"); ind.set(qn("w:type"), "dxa")
    grid = table._tbl.tblGrid
    for child in list(grid): grid.remove(child)
    for width in widths:
        col = OxmlElement("w:gridCol"); col.set(qn("w:w"), str(width)); grid.append(col)
    for row in table.rows:
        for cell, width in zip(row.cells, widths):
            cell_width(cell, width); margins(cell); cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER

def bullet(doc, text):
    p = doc.add_paragraph(style="List Bullet")
    p.add_run(text)
    return p

doc = Document()
sec = doc.sections[0]
sec.page_width = Inches(8.5); sec.page_height = Inches(11)
sec.top_margin = sec.right_margin = sec.bottom_margin = sec.left_margin = Inches(1)
sec.header_distance = sec.footer_distance = Inches(.492)

styles = doc.styles
normal = styles["Normal"]
normal.font.name = "Calibri"; normal.font.size = Pt(11); normal.font.color.rgb = INK
normal.paragraph_format.space_after = Pt(6); normal.paragraph_format.line_spacing = 1.25
for name, size, color, before, after in (("Title", 26, BLUE, 0, 8), ("Heading 1", 16, BLUE, 18, 10), ("Heading 2", 13, BLUE, 14, 7), ("Heading 3", 12, "1F4D78", 10, 5)):
    s = styles[name]; s.font.name = "Calibri"; s.font.size = Pt(size); s.font.color.rgb = RGBColor.from_string(color); s.font.bold = name != "Title"
    s.paragraph_format.space_before = Pt(before); s.paragraph_format.space_after = Pt(after); s.paragraph_format.keep_with_next = True

header = sec.header.paragraphs[0]
header.text = "MEDIGENIE  |  ENGINEERING CONTINUATION RECORD"
header.runs[0].font.size = Pt(8.5); header.runs[0].font.color.rgb = RGBColor(100, 110, 120)
footer = sec.footer.paragraphs[0]; footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
footer.add_run("Account-independent handoff  |  13 August 2026").font.size = Pt(8.5)

p = doc.add_paragraph(style="Title"); p.add_run("MediGenie Account-Independent Handoff")
p = doc.add_paragraph(); p.add_run("Resume point: ").bold = True; p.add_run("Phase 7 - Super Admin dashboard redesign")
p = doc.add_paragraph(); p.add_run("Repository: ").bold = True; p.add_run(r"C:\Users\Akshay Manoj\OneDrive\Personal Old file\Documents\Development\Medigenie")
p = doc.add_paragraph(); p.add_run("Purpose: ").bold = True; p.add_run("Enable any Codex account or developer to resume safely without this chat history.")

doc.add_heading("Immediate continuation instruction", 1)
p = doc.add_paragraph(); p.style = styles["Normal"]
r = p.add_run("Phases 1-6 are accepted."); r.bold = True; r.font.color.rgb = RGBColor(31, 78, 120)
p.add_run(" Resume Phase 7 with separate development and independent QA tracks. Preserve the dirty working tree.")

doc.add_heading("Delivery governance", 1)
for x in ["One phase at a time; a separate developer and independent tester are required.", "Return every QA blocker to development and retest until PASS.", "Require focused tests, regressions, frontend build, backend startup, Docker health, permission and tenant checks.", "Update Markdown and Word logs after acceptance.", "Pharmacy/POS begins only after online consultations and server deployment sign-off."]: bullet(doc, x)

doc.add_heading("Phase register", 1)
rows = [("1", "Permissions/navigation", "Complete", "20/20"), ("2", "Clinic Admin operations", "Complete", "9/9"), ("3", "Onboarding/timezones", "Complete", "11/11"), ("4", "Multi-clinic identity/Patient 360", "Complete", "15/15"), ("5", "Clinic approval/activation", "Complete", "18/18"), ("6", "Platform billing", "Complete", "22/22; broader 24/24"), ("7", "Super Admin dashboard", "In progress", "Agents assigned"), ("8", "Online consultations", "Not started", "-"), ("9", "Server deployment", "Not started", "-"), ("10", "Pharmacy/POS", "Deferred", "After Phase 9")]
t = doc.add_table(rows=1, cols=4); t.alignment = WD_TABLE_ALIGNMENT.LEFT
for i, h in enumerate(("Phase", "Module", "Status", "Evidence")):
    t.rows[0].cells[i].text = h; shade(t.rows[0].cells[i], BLUE)
    for run in t.rows[0].cells[i].paragraphs[0].runs: run.bold = True; run.font.color.rgb = RGBColor(255,255,255)
for row in rows:
    cells = t.add_row().cells
    for i, value in enumerate(row): cells[i].text = value
    if row[2] in ("QA", "Deferred"): shade(cells[2], "FFF4D6")
set_table_geometry(t, [700, 4100, 1900, 2660])

doc.add_heading("Completed work", 1)
completed = [
    ("Phase 1", "Authoritative permission gates, filtered navigation, encounter access and live permission refresh; cross-tenant identifiers rejected."),
    ("Phase 2", "Clinic Admin appointment, encounter, amendment, doctor and schedule workflows completed with tenant and clinical integrity."),
    ("Phase 3", "Actionable onboarding and IANA-timezone scheduling with exactly-once local-to-UTC conversion."),
    ("Phase 4", "Multi-clinic memberships and conservative verified-user-only Patient 360 aggregation with audited PHI access."),
    ("Phase 5", "Governed clinic applications, recoverable provisioning and hashed, expiring, single-use activation with concurrency protection."),
]
for label, text in completed:
    p = doc.add_paragraph(); p.add_run(label + ": ").bold = True; p.add_run(text)

doc.add_heading("Phase 6 implementation and current gate", 1)
p = doc.add_paragraph("Implemented in a ledger isolated from patient invoices: packages, subscriptions, initial-payment approval, seven invoice types, monthly/yearly recurrence, tax/discount/credits, payment allocation/proof/reference, overdue reminders, offline refunds, plan proration, audit and a Super Admin interface.")
for x in ["Money persists as integer minor units with half-up conversion.", "Invoice numbers use an atomic yearly counter and unique index.", "Recurring issuance uses a unique idempotency key with duplicate recovery.", "Payment and refund reservations are concurrency controlled.", "The five initial QA blockers are corrected in source: invoice reversal on refund, actual-period proration, clinic validation, unique refund references, and persistent UI error/retry."]: bullet(doc, x)
p = doc.add_paragraph(); p.add_run("Acceptance status: ").bold = True; p.add_run("Complete. Independent QA passed 22/22; the broader stabilized gate passed 24/24; the frontend image built and Docker services were healthy.")

doc.add_heading("Residual production risk", 1)
p = doc.add_paragraph("Payment and refund changes span multiple MongoDB collections and currently use compensation rather than a database transaction. A process crash between reservation and compensation can leave reconciliation drift. Before production deployment, add or verify a reconciliation state machine/job and operational alerting. This does not replace the immediate Phase 6 QA gate.")

doc.add_heading("Resume checklist", 1)
steps = ["Read CODEX_ACCOUNT_HANDOFF.md, IMPLEMENTATION_ROADMAP.md, MODULE_COMPLETION_LOG.md and QA_FULL_REVIEW_2026-08-13.md.", "Inspect git status and preserve all existing changes.", "Resume Phase 7 with separate development and independent QA agents.", "Implement only the agreed Super Admin dashboard metrics, selectable trend and compact renewal/risk panel.", "Freeze edits, rebuild Docker, and run Phase 7 plus Phase 1-6 clinical/billing regressions.", "Return failures to development and repeat. Do not close on a partial pass.", "On PASS, document Phase 7 completely and only then open Phase 8 online consultations."]
for i, text in enumerate(steps, 1):
    p = doc.add_paragraph(style="List Number"); p.add_run(text)

doc.add_heading("Key files", 1)
for x in ["docs/CODEX_ACCOUNT_HANDOFF.md - full technical continuation record", "docs/SESSION_RESUME_PROMPT.md - ready-to-paste new-account prompt", "docs/MODULE_COMPLETION_LOG.md - phase evidence", "backend/routes/platform_billing_routes.py - Phase 6 backend", "frontend/src/pages/superadmin/PlatformBillingPage.jsx - Phase 6 interface", "backend/tests/test_phase6_platform_billing.py - focused gate"]: bullet(doc, x)

doc.add_heading("Safety constraints", 1)
for x in ["Do not reset, clean, discard, or overwrite the uncommitted working tree.", "Do not expose Git tokens, activation tokens, passwords, PHI or secrets.", "Do not commit, push or deploy without explicit user authorization.", "Backend permissions and tenant isolation are mandatory; interface hiding is insufficient.", "Never merge patients from a shared email or phone alone."]: bullet(doc, x)

for table in doc.tables:
    for row in table.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.space_after = Pt(2)
                for run in p.runs: run.font.name = "Calibri"; run.font.size = Pt(9.5)

doc.core_properties.title = "MediGenie Account-Independent Handoff"
doc.core_properties.subject = "Engineering continuation record through Phase 6"
doc.core_properties.author = "MediGenie Engineering"
doc.save(OUT)
print(OUT)
