"""F-23: concurrency tests (need a real database with row locks, i.e. PostgreSQL; skipped on SQLite)."""
import threading
from datetime import date
from decimal import Decimal
from unittest import skipUnless
from uuid import uuid4
from django.db import connection
from django.test import Client as HttpClient, TransactionTestCase
from django.urls import reverse
from clients.models import Client as BizClient
from companies.models import Membership
from core.testing import join, make_company, make_user
from documents.services import next_document_number
from invoices.models import Invoice
from payments.models import InvoicePayment
from payments.services import record_invoice_payment

R = Membership.Role


def run_parallel(fn, n):
    oks, errors = [], []

    def worker(i):
        try:
            oks.append(fn(i))
        except Exception as exc:  # noqa: BLE001 - recorded and asserted on by the callers
            errors.append(type(exc).__name__)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return oks, errors


@skipUnless(connection.vendor == "postgresql", "row-level locking semantics require PostgreSQL")
class ConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.co = make_company("Conc Co")
        self.user = make_user("cc"); join(self.user, self.co, R.ADMIN)
        self.cl = BizClient.objects.create(company=self.co, name="C")
        self.inv = Invoice.objects.create(
            company=self.co, client=self.cl, document_number=next_document_number(self.co, "INVOICE", date(2026, 11, 1)),
            document_date=date(2026, 11, 1), grand_total=Decimal("1000.00"), status="ISSUED", created_by=self.user)

    def _pay(self, amount, key=None, invoice_pk=None, ref="r"):
        return record_invoice_payment(invoice=Invoice.objects.get(pk=invoice_pk or self.inv.pk), actor=self.user,
                                      payment_date=date(2026, 11, 2), amount=amount, method="UPI", reference=ref,
                                      **({"idempotency_key": key} if key else {}))

    def test_parallel_payments_never_exceed_invoice_total(self):
        oks, errors = run_parallel(lambda i: self._pay("300", ref=f"r{i}"), 12)
        total = sum(p.amount for p in InvoicePayment.objects.filter(invoice=self.inv))
        self.assertEqual((len(oks), total), (3, Decimal("900.00")))

    def test_parallel_replays_of_one_key_create_one_payment(self):
        key = uuid4()
        oks, errors = run_parallel(lambda i: self._pay("100", key=key, ref="same"), 10)
        self.assertEqual((len(oks), errors, InvoicePayment.objects.count()), (10, [], 1))

    def test_one_key_on_two_invoices_creates_one_payment(self):
        inv2 = Invoice.objects.create(company=self.co, client=self.cl, document_number="X/2", document_date=date(2026, 11, 1),
                                      grand_total=Decimal("1000.00"), status="ISSUED", created_by=self.user)
        key = uuid4(); pks = [self.inv.pk, inv2.pk]
        successes, failures = run_parallel(lambda i: self._pay("100", key=key, invoice_pk=pks[i % 2], ref="same"), 8)
        self.assertEqual(len(successes), 4)
        self.assertEqual(failures, ["ValidationError"] * 4)
        self.assertEqual(InvoicePayment.objects.count(), 1)

    def test_document_numbers_are_unique_under_concurrency(self):
        oks, errors = run_parallel(lambda i: next_document_number(self.co, "QUOTATION", date(2026, 11, 5)), 12)
        self.assertEqual((len(set(oks)), errors), (12, []))

    def test_payment_and_cancel_race_never_leaves_cancelled_invoice_with_payment(self):
        def act(i):
            if i % 2 == 0:
                return self._pay("100", ref=f"p{i}")
            http = HttpClient(); http.force_login(self.user)
            s = http.session; s["active_membership_id"] = Membership.objects.get(user=self.user, company=self.co).pk; s.save()
            return http.post(reverse("invoice_cancel", args=[self.inv.pk])).status_code
        run_parallel(act, 6)
        self.inv.refresh_from_db()
        payments = InvoicePayment.objects.filter(invoice=self.inv).count()
        self.assertFalse(self.inv.status == "CANCELLED" and payments > 0, (self.inv.status, payments))

    def test_two_admins_cannot_demote_each_other_to_zero_admins(self):
        second = make_user("cc2"); join(second, self.co, R.ADMIN)
        mem = {u.pk: Membership.objects.get(user=u, company=self.co) for u in (self.user, second)}

        def act(i):
            actor, target = (self.user, second) if i == 0 else (second, self.user)
            http = HttpClient(); http.force_login(actor)
            s = http.session; s["active_membership_id"] = mem[actor.pk].pk; s.save()
            return http.post(reverse("company_team_change_role", args=[mem[target.pk].pk]), {"role": "STAFF"}).status_code
        responses, failures = run_parallel(act, 2)
        self.assertEqual(failures, [])
        self.assertIn(302, responses)
        self.assertTrue(all(code in (302, 403) for code in responses))
        admins = Membership.objects.filter(company=self.co, role=R.ADMIN, is_active=True).count()
        self.assertEqual(admins, 1)
