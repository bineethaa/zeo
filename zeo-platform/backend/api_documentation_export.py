"""Generate portable MediGenie API reference documents from live OpenAPI."""
from io import BytesIO
from datetime import datetime, timezone
from xml.sax.saxutils import escape


def _operations(spec: dict) -> list[dict]:
    methods = {"get", "post", "put", "patch", "delete"}
    rows = []
    for path, operations in (spec.get("paths") or {}).items():
        for method, operation in operations.items():
            if method.lower() not in methods:
                continue
            rows.append({"method": method.upper(), "path": path,
                         "module": (operation.get("tags") or ["Other"])[0],
                         "summary": operation.get("summary") or operation.get("operationId") or "",
                         "description": operation.get("description") or "",
                         "authenticated": bool(operation.get("security")),
                         "parameters": operation.get("parameters") or [],
                         "responses": ", ".join((operation.get("responses") or {}).keys())})
    return sorted(rows, key=lambda row: (row["module"].casefold(), row["path"], row["method"]))


def build_docx(spec: dict) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    section = doc.sections[0]
    section.top_margin = section.bottom_margin = section.left_margin = section.right_margin = Inches(1)
    section.header_distance = section.footer_distance = Inches(0.492)
    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Calibri"; normal._element.rPr.rFonts.set(qn("w:ascii"), "Calibri"); normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(6); normal.paragraph_format.line_spacing = 1.25
    for name, size, color, before, after in (("Heading 1", 16, "2E74B5", 18, 10), ("Heading 2", 13, "2E74B5", 14, 7), ("Heading 3", 12, "1F4D78", 10, 5)):
        style = styles[name]; style.font.name = "Calibri"; style._element.rPr.rFonts.set(qn("w:ascii"), "Calibri")
        style.font.size = Pt(size); style.font.color.rgb = RGBColor.from_string(color)
        style.paragraph_format.space_before = Pt(before); style.paragraph_format.space_after = Pt(after)
    header = section.header.paragraphs[0]; header.text = "MediGenie API Integration Reference"; header.style = normal
    header.runs[0].font.size = Pt(9); header.runs[0].font.color.rgb = RGBColor(100, 116, 139)
    footer = section.footer.paragraphs[0]; footer.text = "Confidential - share only with authorised integration partners"
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER; footer.runs[0].font.size = Pt(8)
    title = doc.add_paragraph(); title.paragraph_format.space_after = Pt(6)
    run = title.add_run("MediGenie API Documentation"); run.bold = True; run.font.size = Pt(24); run.font.color.rgb = RGBColor(15, 76, 129)
    subtitle = doc.add_paragraph(f"Portable integration reference | Generated {datetime.now(timezone.utc).date().isoformat()}")
    subtitle.runs[0].italic = True; subtitle.runs[0].font.color.rgb = RGBColor(71, 85, 105)
    doc.add_heading("Integration essentials", level=1)
    for label, value in (("Base path", "/api"), ("Authentication", "Bearer access token"),
                         ("Format", "JSON / OpenAPI 3"), ("Error responses", "401, 403, 404, 409 and 422 with a detail message")):
        p = doc.add_paragraph(); p.add_run(f"{label}: ").bold = True; p.add_run(value)
    doc.add_paragraph("Use HTTPS, store tokens securely, preserve ISO-8601 dates and clinic timezone, and refresh authoritative availability immediately before booking.")
    rows = _operations(spec); current = None
    for row in rows:
        if row["module"] != current:
            current = row["module"]; doc.add_heading(current, level=1)
        p = doc.add_paragraph(); p.paragraph_format.keep_with_next = True
        method = p.add_run(f'{row["method"]} '); method.bold = True; method.font.color.rgb = RGBColor(37, 99, 235)
        path_run = p.add_run(row["path"]); path_run.bold = True; path_run.font.name = "Consolas"; path_run.font.size = Pt(10)
        if row["summary"]:
            detail = doc.add_paragraph(row["summary"]); detail.paragraph_format.left_indent = Inches(0.18)
        if row["description"] and row["description"] != row["summary"]:
            detail = doc.add_paragraph(row["description"]); detail.paragraph_format.left_indent = Inches(0.18)
        meta = doc.add_paragraph(); meta.paragraph_format.left_indent = Inches(0.18); meta.paragraph_format.space_after = Pt(8)
        meta.add_run("Access policy: ").bold = True; meta.add_run("Bearer token or explicitly public route")
        if row["parameters"]:
            meta.add_run(" | Parameters: ").bold = True; meta.add_run(", ".join(p.get("name", "") for p in row["parameters"]))
        meta.add_run(" | Responses: ").bold = True; meta.add_run(row["responses"] or "Not specified")
    stream = BytesIO(); doc.save(stream); return stream.getvalue()


def build_pdf(spec: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer

    stream = BytesIO(); styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ApiTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=23, leading=28, textColor=colors.HexColor("#0F4C81"), spaceAfter=8))
    styles.add(ParagraphStyle(name="ApiModule", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=colors.HexColor("#2E74B5"), spaceBefore=14, spaceAfter=8))
    styles.add(ParagraphStyle(name="ApiEndpoint", parent=styles["BodyText"], fontName="Helvetica-Bold", fontSize=9.5, leading=13, textColor=colors.HexColor("#0B2545"), spaceAfter=3, wordWrap="CJK"))
    styles.add(ParagraphStyle(name="ApiMeta", parent=styles["BodyText"], fontSize=8.5, leading=12, textColor=colors.HexColor("#475569"), leftIndent=12, spaceAfter=8))
    def page(canvas, document):
        canvas.saveState(); canvas.setFont("Helvetica", 8); canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(inch, 0.55 * inch, "MediGenie API Integration Reference")
        canvas.drawRightString(7.5 * inch, 0.55 * inch, f"Page {document.page}"); canvas.restoreState()
    document = BaseDocTemplate(stream, pagesize=letter, leftMargin=inch, rightMargin=inch, topMargin=0.8*inch, bottomMargin=0.8*inch,
                               title="MediGenie API Documentation", author="MediGenie")
    document.addPageTemplates(PageTemplate(id="reference", frames=[Frame(document.leftMargin, document.bottomMargin, document.width, document.height, id="body")], onPage=page))
    story = [Paragraph("MediGenie API Documentation", styles["ApiTitle"]), Paragraph(f"Portable integration reference | Generated {datetime.now(timezone.utc).date().isoformat()}", styles["Italic"]), Spacer(1, 12),
             Paragraph("Integration essentials", styles["ApiModule"]),
             Paragraph("<b>Base path:</b> /api<br/><b>Authentication:</b> Bearer access token<br/><b>Format:</b> JSON / OpenAPI 3<br/><b>Errors:</b> 401, 403, 404, 409 and 422 with a detail message", styles["BodyText"]), Spacer(1, 8),
             Paragraph("Use HTTPS, secure token storage, ISO-8601 dates, clinic timezone and authoritative availability checks immediately before booking.", styles["BodyText"])]
    current = None
    for row in _operations(spec):
        if row["module"] != current:
            current = row["module"]; story.append(Paragraph(escape(current), styles["ApiModule"]))
        summary = escape(row["summary"] or row["description"] or "No additional description.")
        params = ", ".join(p.get("name", "") for p in row["parameters"]) or "None"
        endpoint = (
            f'<font color="#2563EB"><b>{row["method"]}</b></font> '
            f'<font name="Courier">{escape(row["path"])}</font><br/>'
            f'{summary}<br/>'
            f'<b>Access policy:</b> Bearer token or explicitly public route | '
            f'<b>Parameters:</b> {escape(params)} | '
            f'<b>Responses:</b> {escape(row["responses"] or "Not specified")}'
        )
        story.extend([Spacer(1, 5), Paragraph(endpoint, styles["ApiMeta"])])
    document.build(story); return stream.getvalue()
