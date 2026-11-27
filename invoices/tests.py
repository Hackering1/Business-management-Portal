from datetime import date
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from clients.models import Client
from companies.models import Company, Membership
from .models import Invoice

User = get_user_model()


class InvoiceTenantTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Invoice Alpha", status=Company.Status.ACTIVE, state_code="29")
        self.other = Company.objects.create(name="Invoice Beta", status=Company.Status.ACTIVE, state_code="27")
        self.user = User.objects.create_user(username="inv-admin", email="ia@example.com", password="Strong-pass-123")
        self.membership = Membership.objects.create(user=self.user, company=self.company, role=Membership.Role.ADMIN)
        self.client_record = Client.objects.create(company=self.company, name="Alpha Buyer")
        self.foreign_client = Client.objects.create(company=self.other, name="Private Buyer")

    def activate(self):
        self.client.login(username=self.user.username, password="Strong-pass-123")
        session = self.client.session
        session["active_membership_id"] = self.membership.pk
        session.save()

    def test_invoice_foreign_client_is_not_accessible(self):
        invoice = Invoice.objects.create(company=self.other, document_number="INV/2026-27/000001", document_date=date(2026, 11, 23), client=self.foreign_client, created_by=self.user)
        self.activate()
        self.assertEqual(self.client.get(reverse("invoice_detail", args=[invoice.pk])).status_code, 404)

    def test_invoice_with_payment_cannot_be_cancelled(self):
        from payments.models import InvoicePayment
        invoice = Invoice.objects.create(
            company=self.company, document_number="INV/2026-27/000001",
            document_date=date(2026, 11, 23), client=self.client_record,
            grand_total="100.00", status=Invoice.Status.ISSUED, created_by=self.user,
        )
        InvoicePayment.objects.create(
            company=self.company, invoice=invoice, payment_date=date(2026, 11, 23),
            amount="25.00", method=InvoicePayment.Method.UPI, received_by=self.user,
        )
        self.activate()
        response = self.client.post(reverse("invoice_cancel", args=[invoice.pk]))
        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.ISSUED)

    def test_duplicate_of_quotation_invoice_is_independent_and_keeps_due_interval(self):
        from datetime import timedelta
        from quotations.models import Quotation
        from .models import InvoiceItem
        from documents.services import next_document_number
        self.activate()
        invoice_date = date(2026, 11, 23)
        quotation = Quotation.objects.create(
            company=self.company, document_number="QT/2026-27/000001", document_date=invoice_date,
            client=self.client_record, subject="Accepted source", status=Quotation.Status.ACCEPTED,
            created_by=self.user,
        )
        source = Invoice.objects.create(
            # Allocate the number through the real sequence, as production does; a hand-written
            # number would collide with the next sequence value at the database constraint.
            company=self.company, document_number=next_document_number(self.company, "INVOICE", invoice_date),
            document_date=invoice_date,
            due_date=invoice_date + timedelta(days=30), client=self.client_record,
            quotation=quotation, status=Invoice.Status.ISSUED, grand_total="100.00", created_by=self.user,
        )
        InvoiceItem.objects.create(invoice=source, description="Service", quantity=1, unit_price=100)
        response = self.client.post(reverse("document_duplicate", args=["invoice", source.pk]))
        self.assertEqual(response.status_code, 302)
        duplicate = Invoice.objects.exclude(pk=source.pk).get(company=self.company)
        self.assertEqual(duplicate.status, Invoice.Status.DRAFT)
        self.assertIsNone(duplicate.quotation_id)
        self.assertEqual((duplicate.due_date - duplicate.document_date).days, 30)
        self.assertEqual(duplicate.items.count(), 1)
