"""F-03: enquiry pages must render when an enquiry has no assignee."""
from django.test import Client as HttpClient, TestCase
from django.urls import reverse
from accounts.models import User
from clients.models import Client as BizClient
from companies.models import Company, Membership
from enquiries.models import Enquiry

PW = "Strong-pass-123!xyz"


class UnassignedEnquiryRenderingTests(TestCase):
    def test_list_and_detail_render_for_every_role_without_assignee(self):
        co = Company.objects.create(name="Enq Co", status=Company.Status.ACTIVE, state_code="29")
        cl = BizClient.objects.create(company=co, name="C")
        for role in (Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.STAFF):
            with self.subTest(role=role):
                u = User.objects.create_user(f"u_{role}", f"{role}@example.com", PW)
                m = Membership.objects.create(user=u, company=co, role=role)
                e = Enquiry.objects.create(company=co, enquiry_number=f"ENQ-{role}", title="T", client=cl, created_by=u)
                c = HttpClient(); c.force_login(u)
                s = c.session; s["active_membership_id"] = m.pk; s.save()
                self.assertEqual(c.get(reverse("enquiry_list")).status_code, 200)
                self.assertEqual(c.get(reverse("enquiry_detail", args=[e.pk])).status_code, 200)
                self.assertEqual(c.get(reverse("enquiry_edit", args=[e.pk])).status_code, 200)

    def test_assigned_enquiry_shows_assignee_name(self):
        co = Company.objects.create(name="Enq Co2", status=Company.Status.ACTIVE, state_code="29")
        cl = BizClient.objects.create(company=co, name="C")
        u = User.objects.create_user("asg", "asg@example.com", PW, full_name="Asha Rao")
        m = Membership.objects.create(user=u, company=co, role=Membership.Role.ADMIN)
        Enquiry.objects.create(company=co, enquiry_number="ENQ-A", title="T", client=cl, created_by=u, assigned_to=u)
        c = HttpClient(); c.force_login(u)
        s = c.session; s["active_membership_id"] = m.pk; s.save()
        self.assertContains(c.get(reverse("enquiry_list")), "Asha")
