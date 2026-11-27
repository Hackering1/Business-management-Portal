from datetime import date
from uuid import uuid4
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from clients.models import Client
from companies.models import Company
from documents.services import next_document_number
from invoices.models import Invoice
from .models import InvoicePayment
from .services import record_invoice_payment

User = get_user_model()

class InvoicePaymentTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Payments Ltd", status=Company.Status.ACTIVE)
        self.user = User.objects.create_user(username="pay-admin", email="pay@example.com", password="Strong-pass-123")
        self.client_record = Client.objects.create(company=self.company, name="Paying Client")
        self.invoice = Invoice.objects.create(company=self.company, client=self.client_record,
            document_number=next_document_number(self.company, "INVOICE", date(2026, 11, 23)),
            document_date=date(2026, 11, 23), due_date=date(2026, 12, 23),
            grand_total=Decimal("1000.00"), status=Invoice.Status.ISSUED, created_by=self.user)

    def test_partial_and_full_payment_balance(self):
        record_invoice_payment(invoice=self.invoice, actor=self.user, payment_date=date(2026, 11, 23), amount="300", method="UPI")
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.amount_paid, Decimal("300.00"))
        self.assertEqual(self.invoice.outstanding_amount, Decimal("700.00"))
        self.assertEqual(self.invoice.payment_status, "Partially paid")
        record_invoice_payment(invoice=self.invoice, actor=self.user, payment_date=date(2026, 11, 24), amount="700", method="BANK_TRANSFER")
        self.assertEqual(self.invoice.amount_paid, Decimal("1000.00"))
        self.assertEqual(self.invoice.outstanding_amount, Decimal("0.00"))
        self.assertEqual(self.invoice.payment_status, "Paid")

    def test_overpayment_is_rejected(self):
        with self.assertRaisesMessage(ValidationError, "exceeds the outstanding balance"):
            record_invoice_payment(invoice=self.invoice, actor=self.user, payment_date=date(2026, 11, 23), amount="1000.01", method="CASH")
        self.assertEqual(InvoicePayment.objects.count(), 0)

    def test_payment_must_be_positive(self):
        with self.assertRaises(ValidationError):
            record_invoice_payment(invoice=self.invoice, actor=self.user, payment_date=date(2026, 11, 23), amount="0", method="CASH")

    def test_same_idempotency_key_returns_original_payment(self):
        key = uuid4()
        first = record_invoice_payment(invoice=self.invoice, actor=self.user, payment_date=date(2026, 11, 23),
            amount="250.00", method="UPI", reference="UPI-REF-1", idempotency_key=key)
        replay = record_invoice_payment(invoice=self.invoice, actor=self.user, payment_date=date(2026, 11, 23),
            amount="250.00", method="UPI", reference="UPI-REF-1", idempotency_key=key)
        self.assertEqual(first.pk, replay.pk)
        self.assertEqual(InvoicePayment.objects.count(), 1)
        from documents.models import AuditEvent
        self.assertEqual(AuditEvent.objects.filter(company=self.company, event="PAYMENT_RECEIVED").count(), 1)

    def test_idempotency_key_cannot_be_reused_for_different_payment(self):
        key = uuid4()
        record_invoice_payment(invoice=self.invoice, actor=self.user, payment_date=date(2026, 11, 23),
            amount="250.00", method="UPI", reference="UPI-REF-1", idempotency_key=key)
        with self.assertRaisesMessage(ValidationError, "already used for a different payment"):
            record_invoice_payment(invoice=self.invoice, actor=self.user, payment_date=date(2026, 11, 23),
                amount="300.00", method="UPI", reference="UPI-REF-1", idempotency_key=key)
        self.assertEqual(InvoicePayment.objects.count(), 1)
