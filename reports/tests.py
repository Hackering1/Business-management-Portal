from datetime import date
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from companies.models import Company, Membership
from clients.models import Client
from invoices.models import Invoice
from payments.models import InvoicePayment
from .csv import safe_csv_cell

User = get_user_model()


class CompanyReportTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Report Alpha", status=Company.Status.ACTIVE)
        self.other_company = Company.objects.create(name="Report Beta", status=Company.Status.ACTIVE)
        self.admin = User.objects.create_user(username="report-admin", email="report-admin@example.com", password="Strong-pass-123")
        self.staff = User.objects.create_user(username="report-staff", email="report-staff@example.com", password="Strong-pass-123")
        self.admin_membership = Membership.objects.create(user=self.admin, company=self.company, role=Membership.Role.ADMIN)
        self.staff_membership = Membership.objects.create(user=self.staff, company=self.company, role=Membership.Role.STAFF)
        self.client_record = Client.objects.create(company=self.company, name="Alpha Client")
        self.foreign_client = Client.objects.create(company=self.other_company, name="Private Client")
        self.today = date.today()
        self.admin_invoice = Invoice.objects.create(company=self.company, document_number="INV/RPT/000001", document_date=self.today, due_date=self.today, client=self.client_record, grand_total=Decimal("1000.00"), status=Invoice.Status.ISSUED, created_by=self.admin)
        self.staff_invoice = Invoice.objects.create(company=self.company, document_number="INV/RPT/000002", document_date=self.today, due_date=self.today, client=self.client_record, grand_total=Decimal("500.00"), status=Invoice.Status.ISSUED, created_by=self.staff)
        Invoice.objects.create(company=self.other_company, document_number="INV/RPT/000001", document_date=self.today, client=self.foreign_client, grand_total=Decimal("9900.00"), status=Invoice.Status.ISSUED, created_by=self.admin)
        InvoicePayment.objects.create(company=self.company, invoice=self.admin_invoice, payment_date=self.today, amount=Decimal("250.00"), method=InvoicePayment.Method.UPI, received_by=self.admin)

    def activate(self, user, membership):
        self.client.login(username=user.username, password="Strong-pass-123")
        session = self.client.session
        session["active_membership_id"] = membership.pk
        session.save()

    def test_admin_report_aggregates_only_active_company_data(self):
        self.activate(self.admin, self.admin_membership)
        response = self.client.get(reverse("report_dashboard"), {"start_date": self.today.isoformat(), "end_date": self.today.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["invoice_count"], 2)
        self.assertEqual(response.context["total_invoiced"], Decimal("1500.00"))
        self.assertEqual(response.context["payments_received"], Decimal("250.00"))
        self.assertEqual(response.context["outstanding"], Decimal("1250.00"))

    def test_staff_report_is_limited_to_own_documents(self):
        self.activate(self.staff, self.staff_membership)
        response = self.client.get(reverse("report_dashboard"), {"start_date": self.today.isoformat(), "end_date": self.today.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["invoice_count"], 1)
        self.assertEqual(response.context["total_invoiced"], Decimal("500.00"))

    def test_invoice_csv_does_not_include_other_company_data(self):
        self.activate(self.admin, self.admin_membership)
        response = self.client.get(reverse("invoice_report_csv"), {"start_date": self.today.isoformat(), "end_date": self.today.isoformat()})
        self.assertEqual(response.status_code, 200)
        content = b"".join(response.streaming_content)
        self.assertIn(b"INV/RPT/000001", content)
        self.assertNotIn(b"Private Client", content)
        self.assertNotIn(b"9900.00", content)

    def test_csv_formula_prefix_is_neutralized(self):
        self.assertEqual(safe_csv_cell("=HYPERLINK(1)"), "'=HYPERLINK(1)")
        self.assertEqual(safe_csv_cell("  =HYPERLINK(1)"), "'  =HYPERLINK(1)")
        self.assertEqual(safe_csv_cell("\n=1+1"), "'\n=1+1")
        self.assertEqual(safe_csv_cell("\t@SUM(A1:A2)"), "'\t@SUM(A1:A2)")

    def test_csv_rejects_invalid_date_range(self):
        self.activate(self.admin, self.admin_membership)
        response = self.client.get(reverse("invoice_report_csv"), {"start_date": "2026-12-31", "end_date": "2026-01-01"})
        self.assertEqual(response.status_code, 400)
