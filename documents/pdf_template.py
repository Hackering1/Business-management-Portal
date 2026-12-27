"""Shared "TechNext style" layout for invoices, purchase orders and quotations.

Layout (top to bottom): company block + logo, centred title, bill-to / number+date,
line-item table, totals, amount in words, bank details (invoices), terms/notes and an
"electronically generated" footer. Every figure comes from the persisted document
totals; nothing is recalculated here.
"""
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.utils import timezone
from .branding import draw_portal_stamp, prepared_image, image_buffer
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import HRFlowable, Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

DEFAULT_ACCENT = "#172B4D"
TITLE_BLUE = "#1D4ED8"
RULE = colors.HexColor("#A9B4C8")
ROW_RULE = colors.HexColor("#E3E7EE")
HEADER_BG = colors.HexColor("#E9EBEF")
MUTED = colors.HexColor("#555555")

LABELS = {
    "invoice": {"title": "INVOICE", "number": "Invoice Number", "date": "Invoice Date", "party": "Bill To", "noun": "invoice"},
    "purchase_order": {"title": "PURCHASE ORDER", "number": "PO Number", "date": "PO Date", "party": "Vendor", "noun": "purchase order"},
    "quotation": {"title": "QUOTATION", "number": "Quotation Number", "date": "Quotation Date", "party": "Quotation For", "noun": "quotation"},
}

_FONT_DIRS = ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", "C:/Windows/Fonts")
_font_cache = {}


def _fonts():
    """Return (regular, bold, rupee_symbol). Falls back to Times + 'Rs.' if no ₹-capable font exists."""
    if "fonts" in _font_cache:
        return _font_cache["fonts"]
    result = ("Times-Roman", "Times-Bold", "Rs.")
    for directory, regular_name, bold_name in [("C:/Windows/Fonts", "times.ttf", "timesbd.ttf"), ("/usr/share/fonts/truetype/liberation2", "LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf")] + [(d, "DejaVuSerif.ttf", "DejaVuSerif-Bold.ttf") for d in _FONT_DIRS]:
        regular, bold = Path(directory) / regular_name, Path(directory) / bold_name
        if regular.exists() and bold.exists():
            try:
                pdfmetrics.registerFont(TTFont("DocSerif", str(regular)))
                pdfmetrics.registerFont(TTFont("DocSerif-Bold", str(bold)))
                if 0x20B9 not in pdfmetrics.getFont("DocSerif").face.charWidths or 0x20B9 not in pdfmetrics.getFont("DocSerif-Bold").face.charWidths:
                    continue
                pdfmetrics.registerFontFamily("DocSerif", normal="DocSerif", bold="DocSerif-Bold", italic="DocSerif", boldItalic="DocSerif-Bold")
                result = ("DocSerif", "DocSerif-Bold", "\u20b9")
                break
            except Exception:  # noqa: BLE001 - a broken font file must never block PDF generation
                continue
    _font_cache["fonts"] = result
    return result


# ---------------------------------------------------------------- helpers
_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_hundred(n):
    return _ONES[n] if n < 20 else _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")


def _below_thousand(n):
    parts = []
    if n >= 100:
        parts.append(f"{_ONES[n // 100]} Hundred")
        n %= 100
    if n:
        parts.append(_below_hundred(n))
    return " ".join(parts)


def _indian_words(n):
    if n == 0:
        return "Zero"
    parts = []
    if n >= 10_000_000:
        crores, n = divmod(n, 10_000_000)
        parts.append(f"{_indian_words(crores)} Crore")
    for size, name in ((100_000, "Lakh"), (1000, "Thousand")):
        if n >= size:
            parts.append(f"{_below_thousand(n // size)} {name}")
            n %= size
    if n:
        parts.append(_below_thousand(n))
    return " ".join(parts)


def amount_in_words(amount):
    """'INR Three Hundred Sixty-Five and Eighty Paise Only' (Indian lakh/crore grouping)."""
    amount = Decimal(str(amount or 0)).quantize(Decimal("0.01"))
    rupees, paise = divmod(int(amount * 100), 100)
    text = f"INR {_indian_words(rupees)}"
    if paise:
        text += f" and {_below_hundred(paise)} Paise"
    return f"{text} Only"


def pan_from_gstin(gstin):
    """A GSTIN embeds the holder's PAN in characters 3-12."""
    gstin = (gstin or "").strip().upper()
    return gstin[2:12] if len(gstin) == 15 else ""


def _qty(value):
    value = Decimal(value)
    return f"{value:,.0f}" if value == value.to_integral() else f"{value:,.3f}".rstrip("0").rstrip(".")


def _pct(value):
    value = Decimal(value)
    return f"{value:.0f}%" if value == value.to_integral() else f"{value.normalize():f}%"


def _generated_stamp():
    now = timezone.localtime()
    return f"{now.day}/{now.month}/{now.year}, {now.hour % 12 or 12}:{now:%M:%S} {'am' if now.hour < 12 else 'pm'}"


# ---------------------------------------------------------------- builder
def build_template_pdf(document, document_type):
    if document_type == "quotation":
        from .quotation_pdf import build_quotation_pdf
        return build_quotation_pdf(document)
    labels = LABELS.get(document_type, LABELS["invoice"])
    regular, bold, rupee = _fonts()
    company = document.company
    has_branch = bool(getattr(document, "branch_id", None))
    billing = document.billing_identity if has_branch else {
        "name": company.legal_name or company.name, "address": company.address,
        "email": company.email, "phone": company.phone, "gstin": company.gstin,
    }
    no_gst = has_branch and billing.get("billing_status") == "UNREGISTERED" and not document.tax_total
    try:
        prefs = company.document_settings
    except AttributeError:
        prefs = None
    compact = bool(prefs and prefs.template_style == "COMPACT")
    is_invoice = document_type == "invoice"
    base = 8.5 if compact else 10
    accent_hex = getattr(prefs, "accent_color", DEFAULT_ACCENT) if prefs else DEFAULT_ACCENT
    try:
        title_color = colors.HexColor(TITLE_BLUE if accent_hex.upper() == DEFAULT_ACCENT else accent_hex)
    except (ValueError, TypeError, AttributeError):
        title_color = colors.HexColor(TITLE_BLUE)

    def money(value):
        whole, fraction = f"{abs(Decimal(value)):.2f}".split(".")
        tail = whole[-3:]
        rest = whole[:-3]
        while rest:
            tail = rest[-2:] + "," + tail
            rest = rest[:-2]
        return f"{rupee} {'-' if Decimal(value) < 0 else ''}{tail}.{fraction}"

    normal = ParagraphStyle("n", fontName=regular, fontSize=base, leading=base + 5)
    strong = ParagraphStyle("s", parent=normal, fontName=bold)
    company_name = ParagraphStyle("cn", parent=normal, fontName=bold, fontSize=base + 3, leading=base + 7, spaceAfter=2)
    title = ParagraphStyle("t", parent=normal, fontName=bold, fontSize=base + 6.5, leading=base + 11, alignment=TA_CENTER, textColor=title_color)
    right = ParagraphStyle("r", parent=normal, alignment=TA_RIGHT)
    cell_right = ParagraphStyle("cr", parent=normal, alignment=TA_RIGHT)
    head = ParagraphStyle("h", parent=strong)
    head_right = ParagraphStyle("hr", parent=strong, alignment=TA_RIGHT)
    footer = ParagraphStyle("f", parent=normal, fontSize=base - 1.5, leading=base + 1.5, alignment=TA_CENTER, textColor=MUTED)
    muted = ParagraphStyle("m", parent=normal, fontSize=base - 1, textColor=MUTED, leading=base + 3)

    buffer = BytesIO()
    margin = (12 if compact else 15) * mm
    pdf = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=(11 if is_invoice else 12) * mm, bottomMargin=12 * mm)
    width = A4[0] - 2 * margin - 12  # SimpleDocTemplate's frame has 6pt padding on each side
    story = []

    # --- company block + logo
    company_lines = [escape(line) for line in (billing["address"] or "").splitlines() if line.strip()]
    if has_branch:
        company_lines.insert(0, escape(document.branch_snapshot["branch_name"] + " (" + document.branch_snapshot["branch_code"] + ")"))
    if billing["email"]:
        company_lines.append(f"Email: {escape(billing['email'])}")
    if billing["phone"]:
        company_lines.append(f"Phone: {escape(billing['phone'])}")
    if billing["gstin"]:
        company_lines.append(f"GSTIN: {escape(billing['gstin'])}")
    company_pan = pan_from_gstin(billing["gstin"])
    if company_pan:
        company_lines.append(f"PAN: {company_pan}")
    left_cell = [Paragraph(escape(billing["name"]), company_name), Paragraph("<br/>".join(company_lines), normal)]
    logo_cell = ""
    if (prefs.show_logo if prefs else True) and company.logo:
        try:
            im = prepared_image(company.logo)
            if im is not None:
                logo_cell = Image(image_buffer(im), width=36 * mm, height=24 * mm, kind="proportional", hAlign="RIGHT")
        except (OSError, ValueError):
            logo_cell = ""
    header = Table([[left_cell, logo_cell]], colWidths=[width - 36 * mm, 36 * mm])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0)]))
    story += [header, Spacer(1, 3 * mm), HRFlowable(width="100%", thickness=0.6, color=RULE, spaceAfter=2 * mm)]

    # --- title
    story.append(Paragraph(labels["title"], title))
    marker = {"DRAFT": "DRAFT — not yet issued", "CANCELLED": "CANCELLED"}.get(getattr(document, "status", ""))
    if marker:
        story.append(Paragraph(marker, ParagraphStyle("mk", parent=muted, alignment=TA_CENTER, textColor=colors.HexColor("#B42318"))))
    story += [HRFlowable(width="100%", thickness=0.6, color=RULE, spaceBefore=2 * mm, spaceAfter=3 * mm)]

    # --- bill-to (left) and number/date (right)
    party = getattr(document, "client", None) or getattr(document, "vendor", None)
    items = list(document.items.all())
    party_lines = [Paragraph(f"{labels['party']}:", strong), Paragraph(escape(party.name), strong)]
    detail = []
    if getattr(party, "contact_person", ""):
        detail.append(f"Attn: {escape(party.contact_person)}")
    detail += [escape(line) for line in (party.address or "").splitlines() if line.strip()]
    if party.email:
        detail.append(f"Email: {escape(party.email)}")
    if party.gstin:
        detail.append(f"GSTIN: {escape(party.gstin)}")
    party_pan = pan_from_gstin(party.gstin)
    if party_pan:
        detail.append(f"PAN: {party_pan}")
    if detail:
        party_lines.append(Paragraph("<br/>".join(detail), normal))
    meta = [Paragraph(f"{labels['number']} : <b>{escape(document.document_number)}</b>", right),
            Paragraph(f"{labels['date']} : <b>{document.document_date:%d-%b-%y}</b>", right)]
    for attr, label in (("valid_until", "Valid Until"), ("due_date", "Due Date"), ("expected_delivery_date", "Expected Delivery")):
        value = getattr(document, attr, None)
        if value:
            meta.append(Paragraph(f"{label} : <b>{value:%d-%b-%y}</b>", right))
    if document.place_of_supply_state_code:
        meta.append(Paragraph(f"Place of Supply : <b>{escape(document.get_place_of_supply_state_code_display())} ({document.place_of_supply_state_code})</b>", right))
    block = Table([[party_lines, meta]], colWidths=[width * 0.55, width * 0.45])
    block.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0)]))
    story.append(block)
    if getattr(document, "subject", ""):
        story += [Spacer(1, 2 * mm), Paragraph(f"<b>Subject:</b> {escape(document.subject)}", normal)]
    if getattr(document, "delivery_address", ""):
        story += [Spacer(1, 2 * mm), Paragraph(f"<b>Delivery address:</b> {escape(document.delivery_address).replace(chr(10), '<br/>')}", normal)]
    story.append(Spacer(1, 5 * mm))

    # --- line items
    intra = bool(document.cgst_total or document.sgst_total) and not document.igst_total
    tax_head = "IGST %" if document.igst_total and not intra and not document.cgst_total else "GST %"
    show_hsn = prefs.show_hsn_sac if prefs else True
    rows = [[Paragraph("Item / service description", head), Paragraph("Qty", head_right), Paragraph("Rate", head_right),
             Paragraph(tax_head, head_right), Paragraph("Amount" if no_gst else "Amount incl. GST", head_right)]]
    for item in items:
        description = escape(item.description)
        if show_hsn and item.hsn_sac:
            description += f"<br/><font size='{base - 1.5}' color='#555555'>HSN/SAC: {escape(item.hsn_sac)}</font>"
        discount = getattr(item, "discount_percent", 0)
        if discount:
            description += f"<br/>Discount: {_pct(discount)}"
        unit = getattr(item, "unit", "")
        quantity = _qty(item.quantity) if is_invoice and unit.lower() in ("", "nos", "nos.") else f"{_qty(item.quantity)} {escape(unit)}".strip()
        rows.append([Paragraph(description, normal), Paragraph(quantity, cell_right), Paragraph(money(item.unit_price), cell_right),
                     Paragraph(_pct(item.gst_rate), cell_right), Paragraph(money(item.line_total), cell_right)])
    widths = [width * fraction for fraction in (0.42, 0.10, 0.16, 0.10, 0.22)]
    if no_gst:
        for row in rows:
            row.pop(3)
        widths = [width * fraction for fraction in (0.47, 0.12, 0.19, 0.22)]
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG), ("LINEABOVE", (0, 0), (-1, 0), 0.8, RULE), ("LINEBELOW", (0, 0), (-1, 0), 0.8, RULE),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, ROW_RULE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story += [table, Spacer(1, 2 * mm)]

    # --- totals
    rates = {Decimal(item.gst_rate) for item in items}
    single_rate = next(iter(rates)) if len(rates) == 1 else None
    def tax_label(name, rate):
        return f"{name} ({_pct(rate)}):" if rate is not None else f"{name}:"
    totals = [("Subtotal:", money(document.subtotal))]
    if document.discount_total:
        totals.append(("Discount:", f"- {money(document.discount_total)}"))
    if is_invoice and document.discount_total:
        totals.append(("Taxable Value:", money(getattr(document, "taxable_total", document.subtotal - document.discount_total))))
    if prefs is None or prefs.show_gst_breakdown:
        if document.cgst_total:
            totals.append((tax_label("CGST", single_rate / 2 if single_rate is not None else None), money(document.cgst_total)))
        if document.sgst_total:
            totals.append((tax_label("SGST", single_rate / 2 if single_rate is not None else None), money(document.sgst_total)))
        if document.igst_total:
            totals.append((tax_label("IGST", single_rate), money(document.igst_total)))
    elif document.tax_total:
        totals.append(("GST:", money(document.tax_total)))
    totals.append(("Total Amount:", money(document.grand_total)))
    total_rows = [[Paragraph(label, strong if i == len(totals) - 1 else normal), Paragraph(value, ParagraphStyle("tv", parent=cell_right, fontName=bold if i == len(totals) - 1 else regular))]
                  for i, (label, value) in enumerate(totals)]
    total_table = Table(total_rows, colWidths=[38 * mm, 38 * mm], hAlign="RIGHT")
    total_style = [("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                   ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                   ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor("#222222"))]
    total_table.setStyle(TableStyle(total_style))
    story += [KeepTogether([total_table]), Spacer(1, 3 * mm), HRFlowable(width="100%", thickness=0.6, color=RULE, spaceAfter=3 * mm)]

    # --- amount in words
    story.append(KeepTogether([Paragraph("Amount in words:", strong), Paragraph(amount_in_words(document.grand_total), normal),
                               HRFlowable(width="100%", thickness=0.4, color=RULE, spaceBefore=1 * mm, spaceAfter=3 * mm)]))

    # --- bank details (invoices only: it is the issuer's account for receiving payment)
    if document_type == "invoice" and prefs and not has_branch:
        bank = [prefs.bank_name.upper() if prefs.bank_name else "",
                (prefs.bank_account_name or billing["name"]).upper() if (prefs.bank_name or prefs.bank_account_number) else "",
                f"ACCOUNT NO: {prefs.bank_account_number}" if prefs.bank_account_number else "",
                f"IFSC CODE: {prefs.bank_ifsc}" if prefs.bank_ifsc else "",
                f"BRANCH: {prefs.bank_branch}" if prefs.bank_branch else "",
                f"GSTIN: {billing['gstin']}" if billing['gstin'] and prefs.bank_account_number else ""]
        bank = [line for line in bank if line]
        if bank:
            story.append(KeepTogether([Paragraph("Payment bank details", strong), Spacer(1, 1.5 * mm),
                                       Paragraph("<br/>".join(escape(line) for line in bank), normal), Spacer(1, 3 * mm)]))

    # --- terms / notes
    if document.terms:
        story.append(KeepTogether([Paragraph("Terms &amp; Conditions:", strong), Paragraph(escape(document.terms).replace("\n", "<br/>"), normal), Spacer(1, 3 * mm)]))
    if document.notes:
        story.append(KeepTogether([Paragraph("Notes:", strong), Paragraph(escape(document.notes).replace("\n", "<br/>"), normal), Spacer(1, 3 * mm)]))

    # --- footer
    footer_lines = [f"Electronically generated {labels['noun']}.", f"Generated on {_generated_stamp()}"]
    if not has_branch and prefs and prefs.footer_text and prefs.footer_text.strip() != footer_lines[0]:
        footer_lines.append(escape(prefs.footer_text).replace("\n", "<br/>"))
    story.append(KeepTogether([HRFlowable(width="100%", thickness=0.6, color=RULE, spaceBefore=2 * mm, spaceAfter=2 * mm),
                               Paragraph("<br/>".join(footer_lines), footer)]))

    pdf.build(story, onFirstPage=draw_portal_stamp, onLaterPages=draw_portal_stamp)
    return buffer.getvalue()
