from unittest import skipUnless
from django.db import IntegrityError, connection, transaction
from django.urls import reverse
from inventory.models import Product, ProductCategory, ProductImage
from .helpers import CatalogueCase


class IsolationTests(CatalogueCase):
    def test_list_detail_and_write_ids_scoped(self):
        self.assertNotContains(self.client.get(reverse('inventory_product_list')), 'Foreign secret product')
        for route in ('inventory_product_detail', 'inventory_product_edit', 'inventory_product_image_add'):
            self.assertEqual(self.client.get(reverse(route, args=[self.other_product.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('inventory_product_deactivate', args=[self.other_product.pk])).status_code, 404)

    def test_form_rejects_foreign_relations_and_ignores_company_id(self):
        for data in (self.product_data(category=self.other_cat.pk), self.product_data(base_unit=self.other_unit.pk)):
            response = self.client.post(reverse('inventory_product_create'), data)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].errors)
        response = self.client.post(reverse('inventory_product_create'), self.product_data(company=self.other.pk))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Product.objects.get(sku='NEW-2').company_id, self.company.pk)

    @skipUnless(connection.vendor == 'postgresql', 'Composite constraints require PostgreSQL')
    def test_database_rejects_foreign_relationships_even_without_forms(self):
        operations = [
            lambda: Product.objects.filter(pk=self.product.pk).update(category=self.other_cat),
            lambda: Product.objects.filter(pk=self.product.pk).update(base_unit=self.other_unit),
            lambda: ProductCategory.objects.filter(pk=self.cat.pk).update(parent=self.other_cat),
            lambda: ProductImage.objects.create(company=self.company, product=self.other_product, image='not-a-real-file.png'),
        ]
        for operation in operations:
            with self.assertRaises(IntegrityError), transaction.atomic():
                operation()
                with connection.cursor() as cursor:
                    cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
