from datetime import date
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from companies.models import Company, Membership
from vendors.models import Vendor
from .models import PurchaseOrder, PurchaseOrderItem

User = get_user_model()


class PurchaseOrderTenantTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="PO Alpha", status=Company.Status.ACTIVE, state_code="29")
        self.other = Company.objects.create(name="PO Beta", status=Company.Status.ACTIVE, state_code="27")
        self.admin = User.objects.create_user(username="po-admin", email="poa@example.com", password="Strong-pass-123")
        self.membership = Membership.objects.create(user=self.admin, company=self.company, role=Membership.Role.ADMIN)
        self.vendor = Vendor.objects.create(company=self.company, name="Alpha Supplier")
        self.foreign_vendor = Vendor.objects.create(company=self.other, name="Private Supplier")

    def activate(self):
        self.client.login(username=self.admin.username, password="Strong-pass-123")
        session = self.client.session
        session["active_membership_id"] = self.membership.pk
        session.save()

    def test_vendor_queryset_rejects_foreign_company_vendor(self):
        self.activate()
        response = self.client.post(reverse("purchase_order_create"), {
            "vendor": self.foreign_vendor.pk, "document_date": "2026-11-23", "place_of_supply_state_code": "29",
            "expected_delivery_date": "", "delivery_address": "", "terms": "", "notes": "",
            "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "0", "items-MIN_NUM_FORMS": "1", "items-MAX_NUM_FORMS": "1000",
            "items-0-description": "Item", "items-0-hsn_sac": "", "items-0-quantity": "1", "items-0-unit": "Nos",
            "items-0-unit_price": "50", "items-0-discount_percent": "0", "items-0-gst_rate": "0",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(PurchaseOrder.objects.exists())

    def test_purchase_order_is_company_scoped(self):
        foreign = PurchaseOrder.objects.create(company=self.other, document_number="PO/2026-27/000001", document_date=date(2026, 11, 23), vendor=self.foreign_vendor, created_by=self.admin)
        self.activate()
        self.assertEqual(self.client.get(reverse("purchase_order_detail", args=[foreign.pk])).status_code, 404)
