from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether, Image


def build_document_pdf(document, document_type):
    """Render a quotation, purchase order or invoice with the shared TechNext-style template."""
    from .pdf_template import build_template_pdf
    return build_template_pdf(document, document_type)


def build_enquiry_pdf(enquiry):
    """Render a printable enquiry brief without changing its CRM status."""
    buffer = BytesIO()
    pdf = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm, invariant=True)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="EnquiryMuted", parent=styles["Normal"], fontSize=8, textColor=colors.HexColor("#667085"), leading=11))
    company = enquiry.company
    try:
        preferences = company.document_settings
    except AttributeError:
        preferences = None
    story = []
    if (preferences.show_logo if preferences else True) and company.logo:
        try:
            with company.logo.open("rb") as logo_file:
                story.append(Image(BytesIO(logo_file.read()), width=30 * mm, height=18 * mm, kind="proportional"))
        except (OSError, ValueError):
            pass
    story.append(Paragraph(escape(company.legal_name or company.name), styles["Title"]))
    company_details = [company.address, f"GSTIN: {company.gstin}" if company.gstin else ""]
    story.append(Paragraph("<br/>".join(escape(value) for value in company_details if value), styles["EnquiryMuted"]))
    story.append(Spacer(1, 8 * mm))
    story.append(Paragraph("ENQUIRY BRIEF", styles["Heading1"]))
    story.append(Paragraph(f"<b>Enquiry No:</b> {escape(enquiry.enquiry_number)} &nbsp;&nbsp; <b>Created:</b> {enquiry.created_at:%d %b %Y}", styles["Normal"]))
    story.append(Spacer(1, 5 * mm))
    rows = [
        ["Title", enquiry.title], ["Client", enquiry.client.name],
        ["Status", enquiry.get_status_display()], ["Priority", enquiry.get_priority_display()],
        ["Source", enquiry.source or "—"],
        ["Expected value", f"INR {enquiry.expected_value:,.2f}" if enquiry.expected_value is not None else "—"],
        ["Expected close", enquiry.expected_close_date.strftime("%d %b %Y") if enquiry.expected_close_date else "—"],
        ["Assigned to", str(enquiry.assigned_to) if enquiry.assigned_to else "—"],
        ["Created by", str(enquiry.created_by)],
    ]
    table = Table([[Paragraph(f"<b>{escape(str(label))}</b>", styles["Normal"]), Paragraph(escape(str(value)), styles["Normal"])] for label, value in rows], colWidths=[42 * mm, 125 * mm])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d9e0ea")), ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f4f6fa")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    story.append(table)
    if enquiry.description:
        story.append(Spacer(1, 7 * mm))
        story.append(Paragraph("Description", styles["Heading3"]))
        story.append(Paragraph(escape(enquiry.description).replace("\n", "<br/>"), styles["Normal"]))
    story.append(Spacer(1, 10 * mm))
    footer = preferences.footer_text if preferences else ""
    story.append(Paragraph(escape(footer or "Generated from BizSuite"), styles["EnquiryMuted"]))
    pdf.build(story)
    return buffer.getvalue()
