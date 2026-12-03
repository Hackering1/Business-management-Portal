from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from clients.models import Client
from companies.models import Membership
from core.testing import join, login, make_company, make_user
from documents.models import DocumentAttachment
from enquiries.models import Enquiry
from invoices.models import Invoice
from payments.models import InvoicePayment
from vendors.models import Vendor


class ERPWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Operations")
        cls.foreign = make_company("Foreign operations")
        cls.admin = make_user("erp_admin")
        cls.staff = make_user("erp_staff")
        cls.admin_membership = join(cls.admin, cls.company, Membership.Role.ADMIN)
        cls.staff_membership = join(cls.staff, cls.company, Membership.Role.STAFF)
        cls.party = Client.objects.create(company=cls.company, name="Atlas client")
        cls.foreign_party = Client.objects.create(company=cls.foreign, name="Private Atlas client")
        cls.vendor = Vendor.objects.create(company=cls.company, name="Atlas vendor")
        cls.enquiry = Enquiry.objects.create(
            company=cls.company, client=cls.party, title="Atlas discovery",
            enquiry_number="ENQ-ATLAS", created_by=cls.admin, assigned_to=cls.staff,
        )
        cls.private_enquiry = Enquiry.objects.create(
            company=cls.company, client=cls.party, title="Atlas internal enquiry",
            enquiry_number="ENQ-ATLAS-PRIVATE", created_by=cls.admin,
        )
        cls.draft = Invoice.objects.create(
            company=cls.company, client=cls.party, document_number="ATLAS-OWN",
            document_date=timezone.localdate(), created_by=cls.staff,
        )
        cls.other_draft = Invoice.objects.create(
            company=cls.company, client=cls.party, document_number="ATLAS-PEER",
            document_date=timezone.localdate(), created_by=cls.admin,
        )
        cls.foreign_draft = Invoice.objects.create(
            company=cls.foreign, client=cls.foreign_party, document_number="ATLAS-FOREIGN",
            document_date=timezone.localdate(), created_by=cls.staff,
        )

    def test_search_and_document_center_reuse_workspace_scope(self):
        http = login(self.staff, self.staff_membership)
        response = http.get(reverse("workspace_search"), {"q": "atlas"})
        for visible in ("Atlas client", "Atlas vendor", "ATLAS-OWN"):
            self.assertContains(response, visible)
        for hidden in ("Private Atlas client", "Atlas discovery", "Atlas internal enquiry", "ATLAS-PEER", "ATLAS-FOREIGN"):
            self.assertNotContains(response, hidden)
        response = http.get(reverse("document_center"))
        self.assertContains(response, "ATLAS-OWN")
        self.assertNotContains(response, "ATLAS-PEER")
        self.assertNotContains(response, "ATLAS-FOREIGN")

    def test_document_draft_prefills_only_visible_choices(self):
        staff = login(self.staff, self.staff_membership)
        response = staff.get(reverse("enquiry_detail", args=[self.enquiry.pk]))
        self.assertRedirects(response, reverse("quotation_list"))
        self.assertEqual(staff.post(reverse("enquiry_create")).status_code, 405)

        form = staff.get(reverse("quotation_create"), {"enquiry": self.enquiry.pk}).context["form"]
        self.assertEqual(form.initial["enquiry"], self.enquiry.pk)
        self.assertEqual(form.initial["client"], self.party.pk)
        self.assertEqual(form.initial["subject"], self.enquiry.title)

        form = staff.get(reverse("quotation_create"), {"enquiry": self.private_enquiry.pk}).context["form"]
        self.assertNotIn("enquiry", form.initial)
        form = staff.get(reverse("invoice_create"), {"client": self.foreign_party.pk}).context["form"]
        self.assertNotIn("client", form.initial)
        form = staff.get(reverse("purchase_order_create"), {"vendor": self.vendor.pk}).context["form"]
        self.assertEqual(form.initial["vendor"], self.vendor.pk)

    def test_draft_editors_offer_scoped_party_dropdowns_and_edit_links(self):
        admin = login(self.admin, self.admin_membership)
        staff = login(self.staff, self.staff_membership)
        for document, party, field in (
            ("quotation", self.party, "client"),
            ("invoice", self.party, "client"),
            ("purchase_order", self.vendor, "vendor"),
        ):
            with self.subTest(document=document):
                page = reverse(f"{document}_create")
                edit_url = reverse(f"{field}_edit", args=[party.pk])
                response = admin.get(page)
                self.assertContains(response, f'data-party-edit-url="{edit_url}"')
                self.assertContains(response, f'name="{field}"')
                self.assertNotContains(staff.get(page), "data-party-edit-url")
                self.assertNotContains(response, self.foreign_party.name)

    def test_draft_pdf_preview_is_inline_read_only_and_scoped(self):
        http = login(self.staff, self.staff_membership)
        pdf = lambda invoice: reverse("document_inline_pdf", args=["invoice", invoice.pk])
        response = http.get(pdf(self.draft))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response["Content-Disposition"].startswith("inline;"))
        self.assertTrue(response.content.startswith(b"%PDF-"))
        self.assertFalse(DocumentAttachment.objects.exists())
        self.assertEqual(http.get(pdf(self.other_draft)).status_code, 403)
        self.assertEqual(http.get(pdf(self.foreign_draft)).status_code, 404)
        self.assertEqual(http.post(pdf(self.draft)).status_code, 405)

    def test_overdue_filter_excludes_paid_invoices_and_drafts(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        late, paid = [
            Invoice.objects.create(
                company=self.company, client=self.party, document_number=number,
                status=Invoice.Status.ISSUED, document_date=yesterday, due_date=yesterday,
                grand_total=Decimal("100.00"), created_by=self.admin,
            )
            for number in ("ATLAS-LATE", "ATLAS-PAID")
        ]
        InvoicePayment.objects.create(
            company=self.company, invoice=late, received_by=self.admin, amount=Decimal("25.00"),
            payment_date=yesterday, method=InvoicePayment.Method.CASH,
        )
        InvoicePayment.objects.create(
            company=self.company, invoice=paid, received_by=self.admin, amount=Decimal("100.00"),
            payment_date=yesterday, method=InvoicePayment.Method.CASH,
        )
        response = login(self.admin, self.admin_membership).get(reverse("invoice_list"), {"attention": "overdue"})
        self.assertContains(response, "ATLAS-LATE")
        self.assertNotContains(response, "ATLAS-PAID")
        self.assertNotContains(response, "ATLAS-PEER")
