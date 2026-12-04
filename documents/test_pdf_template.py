import datetime
from decimal import Decimal as D
from types import SimpleNamespace as NS

from django.test import SimpleTestCase

from .document_qr import document_qr_text
from .pdf_template import amount_in_words, build_template_pdf, pan_from_gstin


class _Items:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


def _document(*, igst="55.80", cgst="0", sgst="0", status="ISSUED"):
    prefs = NS(template_style="STANDARD", accent_color="#172B4D", show_logo=False, show_hsn_sac=True, show_gst_breakdown=True,
               footer_text="", bank_name="Example Bank", bank_account_name="", bank_account_number="000000000001",
               bank_ifsc="TEST0000001", bank_branch="")
    company = NS(legal_name="Example Services Private Limited", name="Example Services", address="Bangalore",
                 email="billing@example.com", phone="", gstin="29AAAAA0000A1Z0", logo=None, document_settings=prefs)
    party = NS(name="Example Customer Limited", contact_person="", address="Jaipur", email="", gstin="08BBBBB0000B1Z0")
    item = NS(description="Consulting services", quantity=D(1), unit_price=D("310.00"), gst_rate=D(18), hsn_sac="998313", line_total=D("365.80"))
    return NS(company=company, client=party, document_number="TN/04/26-27", document_date=datetime.date(2026, 10, 13), status=status,
              place_of_supply_state_code="", items=_Items([item]), subtotal=D("310.00"), discount_total=D(0),
              cgst_total=D(cgst), sgst_total=D(sgst), igst_total=D(igst), tax_total=D(igst) + D(cgst) + D(sgst),
              grand_total=D("365.80"), terms="Payment within 15 days.", notes="", get_place_of_supply_state_code_display=lambda: "")


class TemplateHelperTests(SimpleTestCase):
    def test_amount_in_words_matches_issued_invoices(self):
        self.assertEqual(amount_in_words("365.80"), "INR Three Hundred Sixty-Five and Eighty Paise Only")
        self.assertEqual(amount_in_words("94622.85"), "INR Ninety-Four Thousand Six Hundred Twenty-Two and Eighty-Five Paise Only")

    def test_amount_in_words_whole_rupees_and_lakh_grouping(self):
        self.assertEqual(amount_in_words("100000"), "INR One Lakh Only")
        self.assertEqual(amount_in_words("0"), "INR Zero Only")

    def test_pan_is_derived_from_gstin(self):
        self.assertEqual(pan_from_gstin("29AAAAA0000A1Z0"), "AAAAA0000A")
        self.assertEqual(pan_from_gstin(""), "")
        self.assertEqual(pan_from_gstin("short"), "")


class TemplateRenderTests(SimpleTestCase):
    def test_invoice_purchase_order_and_quotation_render_as_pdf(self):
        for kind in ("invoice", "purchase_order", "quotation"):
            with self.subTest(kind=kind):
                self.assertTrue(build_template_pdf(_document(), kind).startswith(b"%PDF"))

    def test_qr_contains_cross_reader_document_details(self):
        document = _document()
        for kind, label, party_label in (("quotation", "Quotation", "Client"), ("invoice", "Invoice", "Client"),
                                        ("purchase_order", "Purchase order", "Vendor")):
            with self.subTest(kind=kind):
                lines = document.items.all() * 5
                payload = document_qr_text(document, kind, document.client, lines)
                self.assertIn(f"{label}: {document.document_number}", payload)
                self.assertIn(f"{party_label}: {document.client.name}", payload)
                self.assertIn("Date: 2026-10-13", payload)
                self.assertIn("Total: INR 365.80", payload)
                self.assertIn("Line items: 5", payload)
                self.assertIn("See PDF for 3 more.", payload)

    def test_intra_state_and_draft_render(self):
        pdf = build_template_pdf(_document(igst="0", cgst="27.90", sgst="27.90", status="DRAFT"), "invoice")
        self.assertTrue(pdf.startswith(b"%PDF"))


class LargeAmountTemplateTests(SimpleTestCase):
    def test_supported_large_crore_totals(self):
        self.assertEqual(amount_in_words("20000000000.00"), "INR Two Thousand Crore Only")
        self.assertIn("Crore", amount_in_words("999999999999.99"))
        document = _document()
        document.grand_total = D("20000000000.00")
        for kind in ("invoice", "purchase_order", "quotation"):
            with self.subTest(kind=kind):
                self.assertTrue(build_template_pdf(document, kind).startswith(b"%PDF"))
