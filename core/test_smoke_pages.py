"""Render sweep: every GET page must render for every role (a crash is never acceptable).

Added after two template crashes (enquiries with no assignee; the quotation/invoice/purchase-order
list pages) went unnoticed because no test ever rendered those pages.
"""
from datetime import date, timedelta
from decimal import Decimal
from django.test import Client as HttpClient, TestCase
from django.urls import reverse
from clients.models import Client as BizClient
from companies.models import Membership
from core.testing import PASSWORD, join, login, make_company, make_user
from documents.services import next_document_number, recalculate_document
from enquiries.models import Enquiry
from invoices.models import Invoice, InvoiceItem
from payments.models import InvoicePayment
from purchase_orders.models import PurchaseOrder, PurchaseOrderItem
from quotations.models import Quotation, QuotationItem
from vendors.models import Vendor

R = Membership.Role


class PageRenderSweepTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.co = make_company("Sweep Co")
        cls.users = {}
        for role in (R.ADMIN, R.MANAGER, R.STAFF):
            u = make_user(f"s_{role.lower()}", f"s_{role.lower()}@example.com")
            cls.users[role] = (u, join(u, cls.co, role))
        admin = cls.users[R.ADMIN][0]
        cls.client_rec = BizClient.objects.create(company=cls.co, name="Sweep Client", gstin="")
        cls.vendor = Vendor.objects.create(company=cls.co, name="Sweep Vendor")
        base = dict(company=cls.co, document_date=date.today(), created_by=cls.users[R.STAFF][0], place_of_supply_state_code="29")

        def doc(model, item_model, fk, status, **kw):
            d = model.objects.create(document_number=next_document_number(cls.co, model.__name__.upper() if model is not PurchaseOrder else "PURCHASE_ORDER", date.today()),
                                     status=status, **base, **kw)
            item_model.objects.create(**{fk: d}, description="Item", quantity=2, unit_price=Decimal("100"), gst_rate=18)
            recalculate_document(d, d.items.all())
            return d
        cls.q_draft = doc(Quotation, QuotationItem, "quotation", "DRAFT", client=cls.client_rec, subject="Draft q")
        cls.q_issued = doc(Quotation, QuotationItem, "quotation", "ISSUED", client=cls.client_rec, subject="Issued q")
        cls.q_accepted = doc(Quotation, QuotationItem, "quotation", "ACCEPTED", client=cls.client_rec, subject="Accepted q")
        cls.i_draft = doc(Invoice, InvoiceItem, "invoice", "DRAFT", client=cls.client_rec, due_date=date.today() + timedelta(days=30))
        cls.i_issued = doc(Invoice, InvoiceItem, "invoice", "ISSUED", client=cls.client_rec, due_date=date.today() - timedelta(days=3))
        cls.po_draft = doc(PurchaseOrder, PurchaseOrderItem, "purchase_order", "DRAFT", vendor=cls.vendor)
        cls.po_issued = doc(PurchaseOrder, PurchaseOrderItem, "purchase_order", "ISSUED", vendor=cls.vendor)
        InvoicePayment.objects.create(company=cls.co, invoice=cls.i_issued, payment_date=date.today(), amount=Decimal("50"), received_by=admin)
        cls.enq_unassigned = Enquiry.objects.create(company=cls.co, enquiry_number="ENQ-S1", title="Unassigned", client=cls.client_rec, created_by=admin)
        cls.enq_assigned = Enquiry.objects.create(company=cls.co, enquiry_number="ENQ-S2", title="Assigned", client=cls.client_rec, created_by=admin, assigned_to=admin)

    def pages(self):
        U = reverse
        return [
            U("dashboard"), U("company_settings"), U("company_team"), U("company_team_invite"), U("company_audit_log"),
            U("client_list"), U("client_create"), U("client_detail", args=[self.client_rec.pk]), U("client_edit", args=[self.client_rec.pk]),
            U("vendor_list"), U("vendor_create"), U("vendor_detail", args=[self.vendor.pk]), U("vendor_edit", args=[self.vendor.pk]),
            U("enquiry_list"), U("enquiry_create"),
            *[U(n, args=[e.pk]) for e in (self.enq_unassigned, self.enq_assigned) for n in ("enquiry_detail", "enquiry_edit")],
            U("quotation_list"), U("quotation_create"),
            *[U("quotation_detail", args=[q.pk]) for q in (self.q_draft, self.q_issued, self.q_accepted)], U("quotation_edit", args=[self.q_draft.pk]),
            U("invoice_list"), U("invoice_create"),
            *[U("invoice_detail", args=[i.pk]) for i in (self.i_draft, self.i_issued)], U("invoice_edit", args=[self.i_draft.pk]),
            U("purchase_order_list"), U("purchase_order_create"),
            *[U("purchase_order_detail", args=[p.pk]) for p in (self.po_draft, self.po_issued)], U("purchase_order_edit", args=[self.po_draft.pk]),
            *[U("document_preview", args=[app, d.pk]) for app, d in (("quotation", self.q_draft), ("quotation", self.q_issued), ("invoice", self.i_draft),
                                                                      ("invoice", self.i_issued), ("purchase_order", self.po_draft), ("purchase_order", self.po_issued))],
            *[U("document_email", args=[app, d.pk]) for app, d in (("quotation", self.q_issued), ("invoice", self.i_issued), ("purchase_order", self.po_issued))],
            U("payment_list"), U("payment_create"), U("report_dashboard"), U("invoice_report_csv"),
            f"{U('invoice_list')}?q=sweep&status=ISSUED", f"{U('quotation_list')}?q=Issued", f"{U('payment_list')}?page=1",
            f"{U('report_dashboard')}?date_from=2020-01-01&date_to=2030-01-01",
        ]

    def test_admin_renders_every_page(self):
        http = login(*self.users[R.ADMIN])
        for url in self.pages():
            with self.subTest(url=url):
                self.assertEqual(http.get(url).status_code, 200)

    def test_no_role_ever_gets_a_server_error(self):
        for role in (R.MANAGER, R.STAFF):
            http = login(*self.users[role])
            for url in self.pages():
                with self.subTest(role=role, url=url):
                    self.assertLess(http.get(url).status_code, 500)

    def test_public_and_platform_pages_render(self):
        anon = HttpClient()
        for name in ("login", "password_reset", "password_reset_done", "password_reset_complete"):
            with self.subTest(name=name):
                self.assertEqual(anon.get(reverse(name)).status_code, 200)
        from accounts.models import User
        User.objects.create_superuser("sweep_root", "sweep_root@example.com", PASSWORD)
        pa = HttpClient(); pa.login(username="sweep_root", password=PASSWORD)
        for name in ("company_admin_list", "company_create"):
            with self.subTest(name=name):
                self.assertEqual(pa.get(reverse(name)).status_code, 200)
