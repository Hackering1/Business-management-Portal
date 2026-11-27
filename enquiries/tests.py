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

    def test_staff_create_enquiry(self):
        self.activate(self.staff_m)
        response = self.client.post(reverse("enquiry_create"), {
            "title": "Website redesign", "client": self.client_record.pk,
            "status": "NEW", "priority": "NORMAL",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Enquiry.objects.filter(company=self.company, created_by=self.staff, title="Website redesign").exists())

    def test_foreign_company_client_rejected(self):
        self.activate(self.staff_m)
        response = self.client.post(reverse("enquiry_create"), {"title": "Invalid", "client": self.foreign_client.pk})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Enquiry.objects.filter(title="Invalid").exists())

    def test_staff_only_sees_created_or_assigned(self):
        own = Enquiry.objects.create(company=self.company, enquiry_number="ENQ-2026-OWN", title="Own", client=self.client_record, created_by=self.staff)
        other = Enquiry.objects.create(company=self.company, enquiry_number="ENQ-2026-OTHER", title="Other", client=self.client_record, created_by=self.admin)
        self.activate(self.staff_m)
        response = self.client.get(reverse("enquiry_list"))
        self.assertContains(response, own.title)
        self.assertNotContains(response, other.title)

    def test_foreign_company_enquiry_is_404(self):
        foreign = Enquiry.objects.create(company=self.other, enquiry_number="ENQ-2026-FOREIGN", title="Foreign", client=self.foreign_client, created_by=self.admin)
        self.activate(self.admin_m)
        self.assertEqual(self.client.get(reverse("enquiry_detail", args=[foreign.pk])).status_code, 404)

    def test_staff_cannot_edit_another_staff_members_enquiry(self):
        other_user = User.objects.create_user(username="other-staff", email="other-staff@example.com", password="Strong-pass-123")
        Membership.objects.create(user=other_user, company=self.company, role=Membership.Role.STAFF)
        record = Enquiry.objects.create(company=self.company, enquiry_number="ENQ-2026-NOTMINE", title="Not mine", client=self.client_record, created_by=other_user)
        self.activate(self.staff_m)
        self.assertEqual(self.client.get(reverse("enquiry_edit", args=[record.pk])).status_code, 404)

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
