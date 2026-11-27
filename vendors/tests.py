from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from companies.models import Company,Membership
from .models import Vendor
User=get_user_model()
class VendorTenantTests(TestCase):
 def setUp(self):
  self.company=Company.objects.create(name="Vendor Alpha",status=Company.Status.ACTIVE); self.other=Company.objects.create(name="Vendor Beta",status=Company.Status.ACTIVE)
  self.admin=User.objects.create_user(username="vendor-admin",email="va@example.com",password="Strong-pass-123"); self.staff=User.objects.create_user(username="vendor-staff",email="vs@example.com",password="Strong-pass-123")
  self.admin_m=Membership.objects.create(user=self.admin,company=self.company,role=Membership.Role.ADMIN); self.staff_m=Membership.objects.create(user=self.staff,company=self.company,role=Membership.Role.STAFF)
  self.foreign=Vendor.objects.create(company=self.other,name="Private Beta Vendor")
 def activate(self,m):
  self.client.login(username=m.user.username,password="Strong-pass-123"); session=self.client.session; session["active_membership_id"]=m.pk; session.save()
 def test_staff_read_only(self):
  self.activate(self.staff_m); self.assertEqual(self.client.get(reverse("vendor_list")).status_code,200); self.assertEqual(self.client.get(reverse("vendor_create")).status_code,403)
 def test_admin_create(self):
  self.activate(self.admin_m); r=self.client.post(reverse("vendor_create"),{"name":"Alpha Supplier","is_active":"on"}); self.assertEqual(r.status_code,302); self.assertTrue(Vendor.objects.filter(company=self.company,name="Alpha Supplier").exists())
 def test_foreign_company_detail_is_404(self):
  self.activate(self.admin_m); self.assertEqual(self.client.get(reverse("vendor_detail",args=[self.foreign.pk])).status_code,404)

 def test_vendor_linked_to_purchase_order_cannot_be_deleted(self):
  from datetime import date
  from purchase_orders.models import PurchaseOrder
  self.activate(self.admin_m)
  po = PurchaseOrder.objects.create(
   company=self.company, vendor=Vendor.objects.create(company=self.company, name="Protected Supplier"),
   document_number="PO/2026-27/000001", document_date=date(2026, 11, 23), created_by=self.admin,
  )
  response = self.client.post(reverse("vendor_delete", args=[po.vendor_id]))
  self.assertEqual(response.status_code, 302)
  self.assertTrue(Vendor.objects.filter(pk=po.vendor_id).exists())
  self.assertTrue(PurchaseOrder.objects.filter(pk=po.pk).exists())


class VendorGstinValidationTests(TestCase):
 def test_vendor_gstin_must_match_gstin_structure(self):
  from .forms import VendorForm
  company=Company.objects.create(name="GST Vendor Ltd",status=Company.Status.ACTIVE)
  form=VendorForm({"name":"GST Supplier","gstin":"NOT-A-GSTIN","is_active":"on"},company=company)
  self.assertFalse(form.is_valid())
  self.assertIn("gstin",form.errors)
