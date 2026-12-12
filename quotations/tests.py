from datetime import date
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from clients.models import Client
from companies.models import Company, Membership
from enquiries.models import Enquiry
from documents.models import DocumentAttachment, DocumentHistory
from documents.services import next_document_number, financial_year
from django.utils import timezone
from .models import Quotation, QuotationItem

User = get_user_model()


class QuotationWorkflowTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Quotation Alpha", status=Company.Status.ACTIVE, state_code="29")
        self.other_company = Company.objects.create(name="Quotation Beta", status=Company.Status.ACTIVE, state_code="27")
        self.admin = User.objects.create_user(username="quote-admin", email="qa@example.com", password="Strong-pass-123")
        self.staff = User.objects.create_user(username="quote-staff", email="qs@example.com", password="Strong-pass-123")
        self.admin_membership = Membership.objects.create(user=self.admin, company=self.company, role=Membership.Role.ADMIN)
        self.staff_membership = Membership.objects.create(user=self.staff, company=self.company, role=Membership.Role.STAFF)
        self.client_record = Client.objects.create(company=self.company, name="Alpha Customer")
        self.foreign_client = Client.objects.create(company=self.other_company, name="Private Beta Customer")

    def activate(self, membership):
        self.client.login(username=membership.user.username, password="Strong-pass-123")
        session = self.client.session
        session["active_membership_id"] = membership.pk
        session.save()

    def test_staff_can_create_quotation_draft(self):
        self.activate(self.staff_membership)
        create_page = self.client.get(reverse("quotation_create"))
        self.assertContains(create_page, "Enquiry Ref No.")
        self.assertFalse(create_page.context["form"].fields["enquiry_reference_number"].required)
        payload = {
            "client": self.client_record.pk, "subject": "Annual support", "document_date": "2026-11-23",
            "valid_until": "2026-12-23", "place_of_supply_state_code": "29", "terms": "Net 15", "notes": "",
            "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "0", "items-MIN_NUM_FORMS": "1", "items-MAX_NUM_FORMS": "1000",
            "items-0-description": "Support package", "items-0-hsn_sac": "", "items-0-quantity": "2",
            "items-0-unit": "Nos", "items-0-unit_price": "100", "items-0-discount_percent": "10", "items-0-gst_rate": "18",
        }
        response = self.client.post(reverse("quotation_create"), payload)
        self.assertEqual(response.status_code, 302)
        quotation = Quotation.objects.get(company=self.company)
        self.assertEqual(quotation.status, Quotation.Status.DRAFT)
        self.assertEqual(quotation.enquiry_reference_number, "")
        self.assertEqual(quotation.document_number, "QT/2026-27/000001")
        self.assertEqual(quotation.grand_total, Decimal("212.40"))
        self.assertEqual(quotation.items.count(), 1)

    def test_foreign_company_client_is_rejected_by_form(self):
        self.activate(self.admin_membership)
        payload = {
            "client": self.foreign_client.pk, "subject": "Cross tenant", "document_date": "2026-11-23",
            "place_of_supply_state_code": "27", "terms": "", "notes": "",
            "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "0", "items-MIN_NUM_FORMS": "1", "items-MAX_NUM_FORMS": "1000",
            "items-0-description": "Item", "items-0-hsn_sac": "", "items-0-quantity": "1",
            "items-0-unit": "Nos", "items-0-unit_price": "100", "items-0-discount_percent": "0", "items-0-gst_rate": "0",
        }
        response = self.client.post(reverse("quotation_create"), payload)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Quotation.objects.filter(company=self.company).exists())

    def test_staff_cannot_view_foreign_company_quotation(self):
        foreign = Quotation.objects.create(company=self.other_company, document_number="QT/2026-27/000001", document_date=date(2026, 11, 23), client=self.foreign_client, subject="Private", created_by=self.admin)
        self.activate(self.staff_membership)
        self.assertEqual(self.client.get(reverse("quotation_detail", args=[foreign.pk])).status_code, 404)

    def test_admin_can_finalize_and_pdf_is_stored(self):
        self.activate(self.admin_membership)
        number = next_document_number(self.company, "QUOTATION", date(2026, 11, 23))
        quotation = Quotation.objects.create(
            company=self.company, document_number=number, document_date=date(2026, 11, 23),
            client=self.client_record, subject="Finalizable", created_by=self.admin,
            place_of_supply_state_code="29",
        )
        QuotationItem.objects.create(quotation=quotation, description="Consulting", quantity=1, unit_price=500, gst_rate=0)
        response = self.client.post(reverse("document_finalize", args=["quotation", quotation.pk]))
        self.assertEqual(response.status_code, 302)
        quotation.refresh_from_db()
        self.assertEqual(quotation.status, Quotation.Status.ISSUED)
        self.assertTrue(DocumentAttachment.objects.filter(object_id=quotation.pk).exists())
        self.assertTrue(DocumentHistory.objects.filter(object_id=quotation.pk, action="FINALIZED").exists())

    def test_duplicate_creates_new_draft_number_and_copies_items(self):
        self.activate(self.staff_membership)
        today = timezone.localdate()
        number = next_document_number(self.company, "QUOTATION", today)
        quotation = Quotation.objects.create(
            company=self.company, document_number=number, document_date=today,
            client=self.client_record, subject="Source quotation", created_by=self.staff,
            place_of_supply_state_code="29",
        )
        QuotationItem.objects.create(quotation=quotation, description="Copied line", quantity=2, unit_price=50, gst_rate=0)
        response = self.client.post(reverse("document_duplicate", args=["quotation", quotation.pk]))
        self.assertEqual(response.status_code, 302)
        duplicate = Quotation.objects.exclude(pk=quotation.pk).get(company=self.company)
        self.assertEqual(duplicate.status, Quotation.Status.DRAFT)
        self.assertEqual(duplicate.document_number, f"QT/{financial_year(today)}/000002")
        self.assertEqual(duplicate.created_by, self.staff)
        self.assertEqual(duplicate.items.count(), 1)
        self.assertEqual(duplicate.grand_total, Decimal("100.00"))

    def test_staff_cannot_finalize_document(self):
        quotation = Quotation.objects.create(company=self.company, document_number="QT/2026-27/000002", document_date=date(2026, 11, 23), client=self.client_record, subject="Draft", created_by=self.staff)
        QuotationItem.objects.create(quotation=quotation, description="Line", quantity=1, unit_price=100, gst_rate=0)
        self.activate(self.staff_membership)
        response = self.client.post(reverse("document_finalize", args=["quotation", quotation.pk]))
        self.assertEqual(response.status_code, 403)
        quotation.refresh_from_db()
        self.assertEqual(quotation.status, Quotation.Status.DRAFT)

class QuotationConversionTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Conversion Ltd", status=Company.Status.ACTIVE, state_code="29")
        self.user = User.objects.create_user(username="convert-admin", email="convert@example.com", password="Strong-pass-123")
        self.client_record = Client.objects.create(company=self.company, name="Conversion Client")
        self.quotation = Quotation.objects.create(company=self.company,
            document_number=next_document_number(self.company, "QUOTATION", date(2026, 11, 23)),
            document_date=date(2026, 11, 23), client=self.client_record, subject="Accepted offer",
            status=Quotation.Status.ACCEPTED, place_of_supply_state_code="29", created_by=self.user)
        QuotationItem.objects.create(quotation=self.quotation, description="Implementation", quantity=2,
            unit_price=500, discount_percent=10, gst_rate=18)

    def test_accepted_quotation_converts_to_one_draft_invoice(self):
        from .conversion import convert_accepted_quotation_to_invoice
        invoice = convert_accepted_quotation_to_invoice(quotation_id=self.quotation.pk, company=self.company, actor=self.user)
        self.assertEqual(invoice.status, "DRAFT")
        self.assertEqual(invoice.client, self.client_record)
        self.assertEqual(invoice.items.count(), 1)
        self.assertEqual(invoice.grand_total, Decimal("1062.00"))
        self.assertEqual(invoice.quotation_id, self.quotation.pk)

    def test_quotation_cannot_be_converted_twice(self):
        from django.core.exceptions import ValidationError
        from .conversion import convert_accepted_quotation_to_invoice
        convert_accepted_quotation_to_invoice(quotation_id=self.quotation.pk, company=self.company, actor=self.user)
        with self.assertRaises(ValidationError):
            convert_accepted_quotation_to_invoice(quotation_id=self.quotation.pk, company=self.company, actor=self.user)
