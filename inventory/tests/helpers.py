from decimal import Decimal
from django.test import TestCase, override_settings
from companies.models import Membership
from core.testing import make_company, make_user, join, login
from inventory.models import InventorySettings, ProductCategory, UnitOfMeasure, Product
from inventory.constants import ProductType


@override_settings(DEBUG=True, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend', STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class CatalogueCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company('Inventory A')
        cls.other = make_company('Inventory B')
        for company in (cls.company, cls.other):
            InventorySettings.objects.create(company=company, is_enabled=True)
        cls.admin = make_user('inv-admin')
        cls.manager = make_user('inv-manager')
        cls.staff = make_user('inv-staff')
        cls.admin_membership = join(cls.admin, cls.company, Membership.Role.ADMIN)
        cls.manager_membership = join(cls.manager, cls.company, Membership.Role.MANAGER)
        cls.staff_membership = join(cls.staff, cls.company, Membership.Role.STAFF)
        cls.cat = ProductCategory.objects.create(company=cls.company, name='Equipment', code='EQ')
        cls.unit = UnitOfMeasure.objects.create(company=cls.company, name='Numbers', code='NOS')
        cls.other_cat = ProductCategory.objects.create(company=cls.other, name='Other equipment', code='EQ')
        cls.other_unit = UnitOfMeasure.objects.create(company=cls.other, name='Other unit', code='NOS')
        cls.product = Product.objects.create(company=cls.company, category=cls.cat, base_unit=cls.unit, name='Local product', sku='LOCAL-1', product_type=ProductType.TRADING, purchase_price=Decimal('1234.56'), selling_price=Decimal('1500.00'))
        cls.other_product = Product.objects.create(company=cls.other, category=cls.other_cat, base_unit=cls.other_unit, name='Foreign secret product', sku='LOCAL-1', product_type=ProductType.TRADING)

    def setUp(self):
        self.client = login(self.admin, self.admin_membership)

    def product_data(self, **kwargs):
        data = dict(name='New product', sku='new-2', product_code='', category=self.cat.pk,
                    base_unit=self.unit.pk, product_type=ProductType.TRADING, hsn_code='8471',
                    gst_rate='18', purchase_price='100', selling_price='150', description='Catalogue entry')
        data.update(kwargs)
        return data
