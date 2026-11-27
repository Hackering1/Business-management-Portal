from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from clients.models import Client
from companies.models import Membership
from core.testing import PASSWORD, join, login, make_company, make_user
from invoices.models import Invoice
from payments.models import InvoicePayment
from quotations.models import Quotation


class DashboardFinancialsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.alpha = make_company("Alpha")
        cls.beta = make_company("Beta")
        cls.admin = make_user("dash_admin")
        cls.staff = make_user("dash_staff")
        cls.admin_m = join(cls.admin, cls.alpha, Membership.Role.ADMIN)
        cls.staff_m = join(cls.staff, cls.alpha, Membership.Role.STAFF)
        cls.client_a = Client.objects.create(company=cls.alpha, name="Acme")
        cls.client_b = Client.objects.create(company=cls.beta, name="Foreign")

    def _invoice(self, company, client, by, number, total, status="ISSUED", due=None):
        return Invoice.objects.create(
            company=company, client=client, created_by=by, document_number=number,
            document_date=self.today, grand_total=Decimal(total), status=status, due_date=due,
        )

    def _pay(self, invoice, amount, by):
        return InvoicePayment.objects.create(
            company=invoice.company, invoice=invoice, amount=Decimal(amount),
            payment_date=self.today, received_by=by,
        )

    def setUp(self):
        self.mine = self._invoice(self.alpha, self.client_a, self.staff, "INV-S1", "1000.00")
        self.other = self._invoice(self.alpha, self.client_a, self.admin, "INV-A1", "500.00", due=self.today - timedelta(days=3))
        self._invoice(self.alpha, self.client_a, self.admin, "INV-DRAFT", "9999.00", status="DRAFT")
        self._invoice(self.beta, self.client_b, self.admin, "INV-BETA", "7777.00")
        self._pay(self.mine, "400.00", self.admin)

    def test_admin_sees_workspace_wide_real_figures(self):
        dash = login(self.admin, self.admin_m).get(reverse("dashboard")).context["dash"]
        self.assertEqual(dash["invoiced_total"], Decimal("1500.00"))
        self.assertEqual(dash["issued_count"], 2)
        self.assertEqual(dash["outstanding_total"], Decimal("1100.00"))
        self.assertEqual(dash["payments_total"], Decimal("400.00"))
        self.assertEqual(dash["overdue_count"], 1)
        self.assertEqual(dash["overdue_total"], Decimal("500.00"))
        self.assertEqual(dash["collection_rate"], 27)

    def test_staff_figures_are_limited_to_their_own_documents(self):
        response = login(self.staff, self.staff_m).get(reverse("dashboard"))
        dash = response.context["dash"]
        self.assertEqual(dash["invoiced_total"], Decimal("1000.00"))
        self.assertEqual(dash["outstanding_total"], Decimal("600.00"))
        self.assertEqual(dash["overdue_count"], 0)
        self.assertContains(response, "Figures reflect documents you created.")

    def test_other_companies_and_drafts_never_leak_into_totals(self):
        response = login(self.admin, self.admin_m).get(reverse("dashboard"))
        self.assertNotContains(response, "7,777")
        self.assertNotContains(response, "9,999")
        self.assertEqual([name for name, _ in response.context["dash"]["top_debtors"]], ["Acme"])

    def test_empty_workspace_renders_without_dummy_data(self):
        empty = make_company("Empty")
        user = make_user("dash_empty")
        membership = join(user, empty, Membership.Role.ADMIN)
        response = login(user, membership).get(reverse("dashboard"))
        dash = response.context["dash"]
        self.assertEqual(dash["outstanding_total"], Decimal("0.00"))
        self.assertFalse(dash["has_series"])
        self.assertEqual(dash["receivable_mix"], [])
        self.assertContains(response, "No invoices or payments in the last six months yet.")

    def test_pending_quotations_counts_only_issued_visible_quotations(self):
        for number, status in (("Q1", "ISSUED"), ("Q2", "DRAFT"), ("Q3", "ACCEPTED")):
            Quotation.objects.create(company=self.alpha, client=self.client_a, created_by=self.admin, document_number=number,
                                     document_date=self.today, grand_total=Decimal("250.00"), status=status)
        dash = login(self.admin, self.admin_m).get(reverse("dashboard")).context["dash"]
        self.assertEqual(dash["pending_quotations"], 1)
        self.assertEqual(dash["pending_quotation_total"], Decimal("250.00"))

    def test_six_month_series_is_zero_filled_and_ordered(self):
        series = login(self.admin, self.admin_m).get(reverse("dashboard")).context["dash"]["series"]
        self.assertEqual(len(series), 6)
        self.assertEqual(series[-1]["invoiced"], Decimal("1500.00"))
        self.assertEqual(series[-1]["collected"], Decimal("400.00"))
        self.assertTrue(all(row["invoiced"] == 0 for row in series[:-1]))
