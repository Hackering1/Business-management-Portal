"""Keep historical enquiry PDFs readable after the screen is retired."""
from django.test import Client as HttpClient, TestCase
from django.urls import reverse
from accounts.models import User
from clients.models import Client as BizClient
from companies.models import Company, Membership
from enquiries.models import Enquiry

PW = "Strong-pass-123!xyz"


class UnassignedEnquiryRenderingTests(TestCase):
    def test_historical_pdf_does_not_require_an_assignee(self):
        company = Company.objects.create(name="Enq Co", status=Company.Status.ACTIVE, state_code="29")
        party = BizClient.objects.create(company=company, name="Customer")
        for role in Membership.Role.values:
            with self.subTest(role=role):
                user = User.objects.create_user(f"u_{role}", f"{role}@example.com", PW)
                membership = Membership.objects.create(user=user, company=company, role=role)
                enquiry = Enquiry.objects.create(company=company, enquiry_number=f"ENQ-{role}",
                                                 title="Historical enquiry", client=party, created_by=user)
                client = HttpClient()
                client.force_login(user)
                session = client.session
                session["active_membership_id"] = membership.pk
                session.save()
                response = client.post(reverse("enquiry_download_pdf", args=[enquiry.pk]))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], "application/pdf")
