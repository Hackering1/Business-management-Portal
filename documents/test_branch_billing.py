from datetime import date
from decimal import Decimal
from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from clients.models import Client
from companies.models import CompanyBranch, Membership
from core.testing import make_company, make_user, join, login
from documents.branches import ensure_branch_issuable
from documents.pdf import build_document_pdf
from inventory.operational_models import Warehouse
from vendors.models import Vendor
from .test_regressions import KINDS, ROW, _items


class BranchBillingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.co = make_company("Example", state="37")
        cls.other = make_company("Other", state="29")
        cls.admin = make_user("billing-admin")
        cls.m = join(cls.admin, cls.co, Membership.Role.ADMIN)
        cls.client_party = Client.objects.create(company=cls.co, name="Client")
        cls.vendor_party = Vendor.objects.create(company=cls.co, name="Supplier", gstin="37AAAAA0000A1Z0")
        cls.ap = CompanyBranch.objects.create(company=cls.co, name="Branch A", code="A", address="Address A", state_code="37", billing_status="UNREGISTERED")
        cls.ka = CompanyBranch.objects.create(company=cls.co, name="Branch B", code="B", address="Address B", phone="12345", state_code="29", billing_status="REGISTERED", gstin="29BBBBB0000B1Z0")
        cls.pending = CompanyBranch.objects.create(company=cls.co, name="Pending", code="P", address="Address P", state_code="29")
        cls.foreign = CompanyBranch.objects.create(company=cls.other, name="Other branch", code="C", address="Foreign address", state_code="29")
        cls.foreign_warehouse = Warehouse.objects.create(company=cls.other, name="Other warehouse", code="X")

    def setUp(self):
        self.http = login(self.admin, self.m)

    def post_document(self, kind, branch, gst="0", state="29"):
        cfg = KINDS[kind]
        party = self.client_party if cfg["party"] == "client" else self.vendor_party
        data = {cfg["party"]: party.pk, "document_date": date.today().isoformat(),
                "branch": branch.pk if branch else "", "place_of_supply_state_code": state,
                **cfg["extra"], **_items([{**ROW, "gst_rate": gst}])}
        return self.http.post(reverse(f"{kind}_create"), data)

    def model(self, kind):
        return apps.get_model({"quotation":"quotations.Quotation","invoice":"invoices.Invoice","purchase_order":"purchase_orders.PurchaseOrder"}[kind])

    def test_new_document_forms_advertise_sales_registration_status(self):
        for kind in KINDS:
            response = self.http.get(reverse(f"{kind}_create"))
            self.assertContains(response, 'data-billing-status="UNREGISTERED"')
            self.assertContains(response, 'data-billing-status="REGISTERED"')
            self.assertContains(response, 'data-branch-sales="false"' if kind == "purchase_order" else 'data-branch-sales="true"')

    def test_all_three_documents_require_a_branch_and_show_saved_identity(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                self.assertEqual(self.post_document(kind, None).status_code, 200)
                self.assertEqual(self.post_document(kind, self.foreign).status_code, 200)
                self.assertEqual(self.model(kind).objects.count(), 0)
                response = self.post_document(kind, self.ap)
                self.assertEqual(response.status_code, 302)
                doc = self.model(kind).objects.get()
                self.assertEqual(doc.branch_id, self.ap.pk)
                self.assertEqual(doc.billing_identity["address"], "Address A")
                self.assertEqual(doc.tax_total, Decimal(0))
                self.assertTrue(doc.branch_without_gst)
                self.assertContains(self.http.get(reverse("document_preview", args=[kind, doc.pk])), "Address A")
                self.assertTrue(build_document_pdf(doc, kind).startswith(b"%PDF"))
                self.assertNotContains(self.http.get(reverse(f"{kind}_list"), {"branch": self.ka.pk}), doc.document_number)
                self.assertContains(self.http.get(reverse(f"{kind}_list"), {"branch": self.ap.pk}), doc.document_number)
                self.assertEqual(self.http.post(reverse("document_finalize", args=[kind, doc.pk])).status_code, 302)
                doc.refresh_from_db()
                self.assertEqual(doc.status, "ISSUED")

    def test_branch_state_and_supplier_state_determine_gst(self):
        self.assertEqual(self.post_document("invoice", self.ka, gst="18").status_code, 302)
        invoice = self.model("invoice").objects.get()
        self.assertEqual(invoice.cgst_total, Decimal("18"))
        self.assertEqual(invoice.sgst_total, Decimal("18"))
        self.assertEqual(invoice.igst_total, 0)
        self.assertEqual(self.post_document("purchase_order", self.ka, gst="18").status_code, 302)
        po = self.model("purchase_order").objects.get()
        self.assertEqual(po.igst_total, Decimal("36"))
        self.assertEqual(po.cgst_total, 0)
        self.assertEqual(self.post_document("quotation", self.ap, gst="18").status_code, 200)
        self.assertFalse(self.model("quotation").objects.exists())

    def test_pending_and_changed_branches_cannot_issue(self):
        self.assertEqual(self.post_document("invoice", self.pending).status_code, 302)
        invoice = self.model("invoice").objects.get()
        self.assertEqual(self.http.get(reverse("document_inline_pdf", args=["invoice", invoice.pk])).status_code, 400)
        self.http.post(reverse("document_finalize", args=["invoice", invoice.pk]))
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "DRAFT")
        self.assertEqual(self.post_document("quotation", self.ap).status_code, 302)
        quote = self.model("quotation").objects.get()
        CompanyBranch.objects.filter(pk=self.ap.pk).update(address="Changed address")
        quote.refresh_from_db()
        self.assertEqual(quote.billing_identity["address"], "Address A")
        with self.assertRaisesMessage(ValueError, "Billing branch has changed"):
            ensure_branch_issuable(quote)

    def test_branch_admin_validation_and_tenant_isolation(self):
        self.assertContains(self.http.get(reverse("company_branches")), "Branch A")
        self.assertNotContains(self.http.get(reverse("company_branches")), "Other branch")
        self.assertEqual(self.http.get(reverse("company_branch_edit", args=[self.foreign.pk])).status_code, 404)
        bad = {"code":"BAD", "name":"Bad", "address":"Address", "state_code":"29",
               "billing_status":"REGISTERED", "gstin":"37AAAAA0000A1Z0", "is_active":"on"}
        self.assertEqual(self.http.post(reverse("company_branch_create"), bad).status_code, 200)
        self.assertFalse(CompanyBranch.objects.filter(code="BAD").exists())
        bad.update(billing_status="UNREGISTERED", gstin="", warehouse=self.foreign_warehouse.pk)
        self.assertEqual(self.http.post(reverse("company_branch_create"), bad).status_code, 200)
        self.assertFalse(CompanyBranch.objects.filter(code="BAD").exists())
        manager = make_user("branch-manager")
        mgr = login(manager, join(manager, self.co, Membership.Role.MANAGER))
        self.assertEqual(mgr.get(reverse("company_branches")).status_code, 200)
        self.assertEqual(mgr.get(reverse("company_branch_create")).status_code, 403)
        bad.pop("warehouse")
        self.assertEqual(self.http.post(reverse("company_branch_create"), bad).status_code, 302)
        self.assertTrue(CompanyBranch.objects.filter(company=self.co, code="BAD").exists())

    def test_conversion_and_duplicate_preserve_branch(self):
        from quotations.conversion import convert_accepted_quotation_to_invoice
        self.assertEqual(self.post_document("quotation", self.ap).status_code, 302)
        quote = self.model("quotation").objects.get()
        self.http.post(reverse("document_finalize", args=["quotation", quote.pk]))
        quote.refresh_from_db()
        quote.status = "ACCEPTED"
        quote.save(update_fields=["status"])
        invoice = convert_accepted_quotation_to_invoice(quotation_id=quote.pk, company=self.co, actor=self.admin)
        self.assertEqual(invoice.branch_snapshot, quote.branch_snapshot)
        self.assertEqual(invoice.branch_id, self.ap.pk)
        self.assertEqual(self.http.post(reverse("document_duplicate", args=["invoice", invoice.pk])).status_code, 302)
        self.assertEqual(self.model("invoice").objects.count(), 2)
        self.assertEqual(self.model("invoice").objects.exclude(pk=invoice.pk).get().branch_id, self.ap.pk)

    def test_both_unregistered_branches_issue_all_document_types_with_durable_pdfs(self):
        from django.contrib.contenttypes.models import ContentType
        from documents.models import DocumentAttachment, DocumentPDFBlob
        self.ka.billing_status = "UNREGISTERED"
        self.ka.gstin = ""
        self.ka.save(update_fields=["billing_status", "gstin"])
        for kind in KINDS:
            for branch, other_branch in ((self.ap, self.ka), (self.ka, self.ap)):
                with self.subTest(kind=kind, branch=branch.code):
                    if kind != "purchase_order":
                        self.assertEqual(self.post_document(kind, branch, gst="18").status_code, 200)
                    self.assertEqual(self.post_document(kind, branch).status_code, 302)
                    doc = self.model(kind).objects.get(branch=branch)
                    self.assertEqual(doc.tax_total, 0)
                    self.assertEqual(doc.billing_identity["address"], branch.address)
                    self.assertEqual(self.http.post(reverse("document_finalize", args=[kind, doc.pk])).status_code, 302)
                    doc.refresh_from_db()
                    self.assertEqual(doc.status, "ISSUED")
                    attachment = DocumentAttachment.objects.get(company=self.co,
                        content_type=ContentType.objects.get_for_model(self.model(kind)), object_id=doc.pk)
                    blob = DocumentPDFBlob.objects.get(company=self.co, name=attachment.file.name)
                    result = self.http.get(reverse("document_inline_pdf", args=[kind, doc.pk]))
                    self.assertEqual(result.status_code, 200)
                    self.assertEqual(b"".join(result.streaming_content), bytes(blob.content))
                    self.assertTrue(bytes(blob.content).startswith(b"%PDF"))
                    self.assertContains(self.http.get(reverse(f"{kind}_list"), {"branch": branch.pk}), doc.document_number)
                    self.assertNotContains(self.http.get(reverse(f"{kind}_list"), {"branch": other_branch.pk}), doc.document_number)
