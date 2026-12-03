from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from clients.models import Client
from companies.models import Company, Membership
from .models import Enquiry

User = get_user_model()


class EnquiryTenantTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Enquiry Alpha", status=Company.Status.ACTIVE)
        self.other = Company.objects.create(name="Enquiry Beta", status=Company.Status.ACTIVE)
        self.admin = User.objects.create_user(username="enquiry-admin", email="ea@example.com", password="Strong-pass-123")
        self.staff = User.objects.create_user(username="enquiry-staff", email="es@example.com", password="Strong-pass-123")
        self.admin_m = Membership.objects.create(user=self.admin, company=self.company, role=Membership.Role.ADMIN)
        self.staff_m = Membership.objects.create(user=self.staff, company=self.company, role=Membership.Role.STAFF)
        self.client_record = Client.objects.create(company=self.company, name="Alpha Customer")
        self.foreign_client = Client.objects.create(company=self.other, name="Beta Customer")

    def activate(self, membership):
        self.client.login(username=membership.user.username, password="Strong-pass-123")
        session = self.client.session
        session["active_membership_id"] = membership.pk
        session.save()

    def test_retired_screens_redirect_and_cannot_create_or_change_records(self):
        record = Enquiry.objects.create(company=self.company, enquiry_number="ENQ-LEGACY",
                                        title="Historical enquiry", client=self.client_record, created_by=self.staff)
        self.activate(self.staff_m)
        for name, args in (("enquiry_list", []), ("enquiry_create", []),
                           ("enquiry_detail", [record.pk]), ("enquiry_edit", [record.pk]),
                           ("enquiry_delete", [record.pk])):
            with self.subTest(name=name):
                url = reverse(name, args=args)
                self.assertRedirects(self.client.get(url), reverse("quotation_list"))
                self.assertEqual(self.client.post(url, {"title": "New title"}).status_code, 405)
        self.assertEqual(list(Enquiry.objects.values_list("title", flat=True)), ["Historical enquiry"])

    def test_historical_download_cannot_cross_company_or_bypass_staff_scope(self):
        foreign = Enquiry.objects.create(company=self.other, enquiry_number="ENQ-FOREIGN", title="Foreign",
                                         client=self.foreign_client, created_by=self.admin)
        peer = Enquiry.objects.create(company=self.company, enquiry_number="ENQ-PEER", title="Peer",
                                      client=self.client_record, created_by=self.admin)
        self.activate(self.staff_m)
        for record in (foreign, peer):
            self.assertEqual(self.client.post(reverse("enquiry_download_pdf", args=[record.pk])).status_code, 404)

    def test_company_user_can_download_enquiry_pdf(self):
        record = Enquiry.objects.create(
            company=self.company, enquiry_number="ENQ-2026-PDF", title="PDF enquiry",
            client=self.client_record, description="A sample enquiry brief", created_by=self.admin,
        )
        self.activate(self.admin_m)
        response = self.client.post(reverse("enquiry_download_pdf", args=[record.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))
        from documents.models import DocumentAttachment
        self.assertTrue(DocumentAttachment.objects.filter(company=self.company, object_id=record.pk, document_type="ENQUIRY").exists())
