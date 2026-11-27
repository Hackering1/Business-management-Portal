"""F-23: payment view behaviour (create, idempotent double submit, authorization, isolation)."""
from datetime import date
from decimal import Decimal
from uuid import uuid4
from django.test import TestCase
from django.urls import reverse
from clients.models import Client as BizClient
from companies.models import Membership
from core.testing import join, login, make_company, make_user
from documents.services import next_document_number
from invoices.models import Invoice
from payments.models import InvoicePayment

R = Membership.Role


class PaymentViewTests(TestCase):
    def setUp(self):
        self.co = make_company("Pay Co")
        self.mgr = make_user("pm"); self.mm = join(self.mgr, self.co, R.MANAGER)
        self.staff = make_user("ps"); self.sm = join(self.staff, self.co, R.STAFF)
        self.cl = BizClient.objects.create(company=self.co, name="C")
        self.inv = self._invoice(self.co, self.cl, self.mgr, "500.00")
        self.http = login(self.mgr, self.mm)

    def _invoice(self, co, cl, user, total, status="ISSUED"):
        return Invoice.objects.create(company=co, client=cl, document_number=next_document_number(co, "INVOICE", date.today()),
                                      document_date=date.today(), grand_total=Decimal(total), status=status, created_by=user)

    def _data(self, invoice=None, amount="200.00", key=None):
        return {"invoice": (invoice or self.inv).pk, "payment_date": date.today().isoformat(), "amount": amount,
                "method": "UPI", "reference": "R1", "notes": "", "idempotency_key": str(key or uuid4())}

    def test_manager_records_partial_payment(self):
        r = self.http.post(reverse("payment_create"), self._data())
        self.assertEqual(r.status_code, 302)
        self.assertEqual(InvoicePayment.objects.get().amount, Decimal("200.00"))
        self.assertEqual(Invoice.objects.get(pk=self.inv.pk).amount_paid, Decimal("200.00"))

    def test_double_submit_with_same_key_records_once(self):
        data = self._data()
        self.assertEqual(self.http.post(reverse("payment_create"), data).status_code, 302)
        self.assertEqual(self.http.post(reverse("payment_create"), data).status_code, 302)
        self.assertEqual(InvoicePayment.objects.count(), 1)

    def test_same_key_with_different_amount_is_refused(self):
        key = uuid4()
        self.http.post(reverse("payment_create"), self._data(amount="100.00", key=key))
        r = self.http.post(reverse("payment_create"), self._data(amount="150.00", key=key))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(InvoicePayment.objects.count(), 1)

    def test_overpayment_refused(self):
        r = self.http.post(reverse("payment_create"), self._data(amount="500.01"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(InvoicePayment.objects.count(), 0)

    def test_payment_on_draft_or_cancelled_invoice_refused(self):
        for status in ("DRAFT", "CANCELLED"):
            inv = self._invoice(self.co, self.cl, self.mgr, "100.00", status=status)
            r = self.http.post(reverse("payment_create"), self._data(invoice=inv, amount="10.00"))
            self.assertEqual(r.status_code, 200)
        self.assertEqual(InvoicePayment.objects.count(), 0)

    def test_staff_cannot_record_or_open_payment_form(self):
        staff_http = login(self.staff, self.sm)
        self.assertEqual(staff_http.get(reverse("payment_create")).status_code, 403)
        self.assertEqual(staff_http.post(reverse("payment_create"), self._data()).status_code, 403)
        self.assertEqual(InvoicePayment.objects.count(), 0)

    def test_foreign_company_invoice_cannot_be_paid(self):
        other = make_company("Other Pay Co"); ou = make_user("opu"); join(ou, other, R.ADMIN)
        oc = BizClient.objects.create(company=other, name="OC")
        foreign = self._invoice(other, oc, ou, "300.00")
        r = self.http.post(reverse("payment_create"), self._data(invoice=foreign, amount="10.00"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(InvoicePayment.objects.count(), 0)

    def test_missing_idempotency_key_is_rejected(self):
        data = self._data(); del data["idempotency_key"]
        self.assertEqual(self.http.post(reverse("payment_create"), data).status_code, 200)
        self.assertEqual(InvoicePayment.objects.count(), 0)

    def test_cancelled_invoice_with_payment_is_impossible(self):
        self.http.post(reverse("payment_create"), self._data())
        self.http.post(reverse("invoice_cancel", args=[self.inv.pk]))
        self.assertEqual(Invoice.objects.get(pk=self.inv.pk).status, "ISSUED")
