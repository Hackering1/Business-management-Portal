from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from inventory.models import Product, ProductCategory
from .helpers import CatalogueCase


class ModelTests(CatalogueCase):
    def test_negative_prices_and_expiry_configuration(self):
        for changes in ({'purchase_price': -1}, {'selling_price': -1}, {'gst_rate': 101}, {'track_expiry': True}):
            obj = Product(company=self.company, category=self.cat, base_unit=self.unit, name='Invalid', sku='BAD', product_type='TRADING', **changes)
            with self.assertRaises(ValidationError):
                obj.full_clean()
            with self.assertRaises(IntegrityError), transaction.atomic():
                obj.save()

    def test_sku_unique_in_company_and_reusable_across_companies(self):
        self.assertEqual(Product.objects.filter(sku='LOCAL-1').count(), 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.create(company=self.company, category=self.cat, base_unit=self.unit, name='Duplicate', sku='LOCAL-1', product_type='TRADING')

    def test_category_cycle(self):
        child = ProductCategory.objects.create(company=self.company, parent=self.cat, name='Child', code='CHILD')
        self.cat.parent = child
        with self.assertRaises(ValidationError):
            self.cat.full_clean()

    def test_code_normalization_constraint(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductCategory.objects.create(company=self.company, code='lower', name='Invalid')

    def test_industry_independent_stock_types(self):
        for kind in ('SPARE', 'CONSUMABLE', 'TOOL'):
            item = Product(company=self.company, category=self.cat, base_unit=self.unit, name=kind, sku=kind, product_type=kind)
            item.full_clean()
            item.save()
            self.assertEqual(Product.objects.get(pk=item.pk, company=self.company).product_type, kind)
