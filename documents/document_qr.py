from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.barcode.qrencoder import QR8bitByte, QRECI
from reportlab.graphics.shapes import Drawing
from reportlab.lib.units import mm


def _text(value, limit):
    text = " ".join(str(value or "").split())
    encoded = text.encode("utf-8")
    if len(encoded) > limit:
        return encoded[:limit - 3].decode("utf-8", errors="ignore").rstrip() + "..."
    return text


def document_qr_text(document, kind, party, items):
    title = {"quotation": "Quotation", "invoice": "Invoice", "purchase_order": "Purchase order"}[kind]
    party_label = "Vendor" if kind == "purchase_order" else "Client"
    status = getattr(document, "status", "")
    rows = [
        f"{title}: {_text(document.document_number, 60)}",
        f"Date: {document.document_date:%Y-%m-%d}",
        f"Company: {_text(document.company.legal_name or document.company.name, 72)}",
        f"{party_label}: {_text(party.name, 72)}",
        f"GST: INR {document.tax_total:.2f}",
        f"Total: INR {document.grand_total:.2f}",
    ]
    if status:
        rows.append(f"Status: {status.replace('_', ' ').title()}")
    if items:
        rows.append(f"Line items: {len(items)}")
        for item in items[:2]:
            quantity = f"{item.quantity:f}"
            if "." in quantity:
                quantity = quantity.rstrip("0").rstrip(".")
            unit = _text(getattr(item, "unit", ""), 12)
            rows.append(f"- {_text(item.description, 48)} x {quantity} {unit}".rstrip())
        if len(items) > 2:
            rows.append(f"See PDF for {len(items) - 2} more.")
    return "\n".join(rows)


def document_qr(document, kind, party, items, width):
    text = document_qr_text(document, kind, party, items)
    # ECI 26 declares UTF-8 for names and descriptions containing non-ASCII text.
    payload = text if text.isascii() else [QRECI(26), QR8bitByte(text)]
    size = 34 * mm
    widget = QrCodeWidget(payload, x=width - size, barWidth=size, barHeight=size, barLevel="M")
    drawing = Drawing(width, size)
    drawing.add(widget)
    return drawing
