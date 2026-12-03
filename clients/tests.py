from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from companies.models import Company,Membership
from .models import Client
User=get_user_model()
class ClientTenantTests(TestCase):
 def setUp(self):
  self.company=Company.objects.create(name="Client Alpha",status=Company.Status.ACTIVE); self.other=Company.objects.create(name="Client Beta",status=Company.Status.ACTIVE)
  self.admin=User.objects.create_user(username="client-admin",email="ca@example.com",password="Strong-pass-123"); self.staff=User.objects.create_user(username="client-staff",email="cs@example.com",password="Strong-pass-123")
  self.admin_m=Membership.objects.create(user=self.admin,company=self.company,role=Membership.Role.ADMIN); self.staff_m=Membership.objects.create(user=self.staff,company=self.company,role=Membership.Role.STAFF)
  self.foreign=Client.objects.create(company=self.other,name="Private Beta Client")
 def activate(self,m):
  self.client.login(username=m.user.username,password="Strong-pass-123"); session=self.client.session; session["active_membership_id"]=m.pk; session.save()
 def test_staff_read_only(self):
  self.activate(self.staff_m); self.assertEqual(self.client.get(reverse("client_list")).status_code,200); self.assertEqual(self.client.get(reverse("client_create")).status_code,403)
 def test_admin_create_scopes_to_active_company(self):
  self.activate(self.admin_m); r=self.client.post(reverse("client_create"),{"name":"Alpha Customer","company":self.other.pk,"is_active":"on"}); self.assertEqual(r.status_code,302); self.assertTrue(Client.objects.filter(company=self.company,name="Alpha Customer").exists())
 def test_foreign_company_detail_is_404(self):
  self.activate(self.admin_m); self.assertEqual(self.client.get(reverse("client_detail",args=[self.foreign.pk])).status_code,404)

 def test_client_linked_to_enquiry_cannot_be_deleted(self):
  from enquiries.models import Enquiry
  Enquiry.objects.create(company=self.company, enquiry_number="ENQ-TEST-1", title="Protected history", client=Client.objects.create(company=self.company, name="Used client"), created_by=self.admin)
  used = Client.objects.get(name="Used client")
  self.activate(self.admin_m)
  response = self.client.post(reverse("client_delete", args=[used.pk]))
  self.assertEqual(response.status_code, 302)
  self.assertTrue(Client.objects.filter(pk=used.pk).exists())


class DestructiveActionSecurityTests(TestCase):
 def test_client_delete_requires_csrf_token(self):
  from django.test import Client as DjangoClient
  company=Company.objects.create(name="CSRF Alpha",status=Company.Status.ACTIVE)
  user=User.objects.create_user(username="csrf-admin",email="csrf@example.com",password="Strong-pass-123")
  membership=Membership.objects.create(user=user,company=company,role=Membership.Role.ADMIN)
  record=Client.objects.create(company=company,name="Protected Customer")
  browser=DjangoClient(enforce_csrf_checks=True)
  browser.login(username=user.username,password="Strong-pass-123")
  session=browser.session; session["active_membership_id"]=membership.pk; session.save()
  response=browser.post(reverse("client_delete",args=[record.pk]))
  self.assertEqual(response.status_code,403)
  self.assertTrue(Client.objects.filter(pk=record.pk).exists())


class ClientGstinValidationTests(TestCase):
 def test_client_gstin_must_match_gstin_structure(self):
  from .forms import ClientForm
  company=Company.objects.create(name="GST Client Ltd",status=Company.Status.ACTIVE)
  form=ClientForm({"name":"GST Customer","gstin":"NOT-A-GSTIN","is_active":"on"},company=company)
  self.assertFalse(form.is_valid())
  self.assertIn("gstin",form.errors)


class ClientHistoryTests(TestCase):
    def test_delete_message_covers_clients_linked_only_to_an_invoice(self):
        from core.testing import join, login, make_company, make_user
        from django.utils import timezone
        from invoices.models import Invoice

        company = make_company()
        admin = make_user('history-test-admin')
        client = Client.objects.create(company=company, name='Client with invoice only')
        browser = login(admin, join(admin, company, Membership.Role.ADMIN))
        Invoice.objects.create(company=company, client=client, document_number='QA-INV',
                               document_date=timezone.localdate(), created_by=admin)
        response = browser.post(reverse('client_delete', args=[client.pk]), follow=True)
        self.assertContains(response, 'This client has linked business records.')
        self.assertTrue(Client.objects.filter(pk=client.pk).exists())
