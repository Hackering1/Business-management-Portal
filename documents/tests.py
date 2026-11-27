from decimal import Decimal
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.test import TestCase
from companies.models import Company
from .services import calculate_line_item, financial_year, next_document_number

User = get_user_model()


class DocumentCalculationTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Tax Test Ltd", state_code="29")

    def item(self):
        return SimpleNamespace(
            quantity=Decimal("2.000"), unit_price=Decimal("100.00"),
            discount_percent=Decimal("10.00"), gst_rate=Decimal("18.00"),
            taxable_amount=Decimal("0.00"), cgst_amount=Decimal("0.00"),
            sgst_amount=Decimal("0.00"), igst_amount=Decimal("0.00"),
            line_total=Decimal("0.00"),
        )

    def test_intra_state_tax_splits_cgst_and_sgst(self):
        item = self.item()
        totals = calculate_line_item(item, "29", "29")
        self.assertEqual(totals["taxable"], Decimal("180.00"))
        self.assertEqual(totals["cgst"], Decimal("16.20"))
        self.assertEqual(totals["sgst"], Decimal("16.20"))
        self.assertEqual(totals["igst"], Decimal("0.00"))
        self.assertEqual(totals["total"], Decimal("212.40"))

    def test_inter_state_tax_uses_igst(self):
        item = self.item()
        totals = calculate_line_item(item, "29", "27")
        self.assertEqual(totals["cgst"], Decimal("0.00"))
        self.assertEqual(totals["sgst"], Decimal("0.00"))
        self.assertEqual(totals["igst"], Decimal("32.40"))

    def test_tax_requires_company_state_and_place_of_supply(self):
        with self.assertRaisesMessage(ValueError, "Set the company's state code"):
            calculate_line_item(self.item(), "", "29")

    def test_gst_rate_above_one_hundred_percent_is_rejected_by_service(self):
        item = self.item()
        item.gst_rate = Decimal("100.01")
        with self.assertRaisesMessage(ValueError, "GST percentage is invalid"):
            calculate_line_item(item, "29", "29")

    def test_financial_year_starts_in_april(self):
        from datetime import date
        self.assertEqual(financial_year(date(2026, 3, 31)), "2025-26")
        self.assertEqual(financial_year(date(2026, 4, 1)), "2026-27")

    def test_document_number_sequence_is_company_and_type_scoped(self):
        from datetime import date
        second_company = Company.objects.create(name="Other Tax Ltd", state_code="27")
        first = next_document_number(self.company, "QUOTATION", date(2026, 5, 1))
        second = next_document_number(self.company, "QUOTATION", date(2026, 5, 1))
        po = next_document_number(self.company, "PURCHASE_ORDER", date(2026, 5, 1))
        other = next_document_number(second_company, "QUOTATION", date(2026, 5, 1))
        self.assertEqual(first, "QT/2026-27/000001")
        self.assertEqual(second, "QT/2026-27/000002")
        self.assertEqual(po, "PO/2026-27/000001")
        self.assertEqual(other, "QT/2026-27/000001")

class DocumentEmailTests(TestCase):
    def test_email_submission_attaches_stored_pdf_and_records_history(self):
        from datetime import date
        from django.contrib.auth import get_user_model
        from django.core.files.base import ContentFile
        from django.contrib.contenttypes.models import ContentType
        from django.core import mail
        from django.test import override_settings
        from clients.models import Client
        from companies.models import Company
        from .models import DocumentAttachment, DocumentEmailLog
        from .emailing import send_financial_document_email
        from quotations.models import Quotation
        User = get_user_model()
        company = Company.objects.create(name="Mail Ltd", status=Company.Status.ACTIVE)
        user = User.objects.create_user(username="mail-user", email="mail@example.com", password="Strong-pass-123")
        client = Client.objects.create(company=company, name="Mail Client", email="customer@example.com")
        quotation = Quotation.objects.create(company=company, document_number="QT/2026-27/000001",
            document_date=date(2026, 11, 23), client=client, subject="Mail test",
            status=Quotation.Status.ISSUED, created_by=user)
        attachment = DocumentAttachment(company=company,
            content_type=ContentType.objects.get_for_model(quotation), object_id=quotation.pk,
            document_type="QUOTATION", original_filename="quote.pdf", generated_by=user)
        attachment.file.save("quote.pdf", ContentFile(b"%PDF-test"), save=True)
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            log = send_financial_document_email(quotation, "quotation", user, "customer@example.com", "Your quote", "Attached")
        self.assertEqual(log.status, DocumentEmailLog.Status.SENT)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].attachments[0][0], "QT-2026-27-000001.pdf")

class DocumentEmailFailureTests(TestCase):
    def test_email_failure_does_not_expose_provider_exception_to_tenant_log(self):
        from datetime import date
        from unittest.mock import patch
        from django.core.files.base import ContentFile
        from django.contrib.contenttypes.models import ContentType
        from clients.models import Client
        from companies.models import Company
        from quotations.models import Quotation
        from .emailing import send_financial_document_email
        from .models import DocumentAttachment, DocumentEmailLog

        company = Company.objects.create(name="Mail Failure Ltd", status=Company.Status.ACTIVE)
        user = User.objects.create_user(username="mail-failure", email="mail-failure@example.com", password="Strong-pass-123")
        client = Client.objects.create(company=company, name="Failure Customer")
        quotation = Quotation.objects.create(
            company=company, document_number="QT/2026-27/000099", document_date=date(2026, 11, 24),
            client=client, subject="Failure test", status=Quotation.Status.ISSUED, created_by=user,
        )
        attachment = DocumentAttachment(
            company=company, content_type=ContentType.objects.get_for_model(quotation),
            object_id=quotation.pk, document_type="QUOTATION", original_filename="quote.pdf", generated_by=user,
        )
        attachment.file.save("quote.pdf", ContentFile(b"%PDF-test"), save=True)
        with patch("documents.emailing.EmailMessage.send", side_effect=RuntimeError("SMTP password=private-secret")):
            log = send_financial_document_email(
                quotation, "quotation", user, "customer@example.com", "Your quote", "Attached"
            )
        self.assertEqual(log.status, DocumentEmailLog.Status.FAILED)
        self.assertNotIn("private-secret", log.error_message)
        self.assertIn("RuntimeError", log.error_message)
