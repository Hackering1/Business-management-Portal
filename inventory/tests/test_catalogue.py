from django.urls import reverse
from documents.models import AuditEvent
from inventory.models import Product, ProductCategory, UnitOfMeasure
from .helpers import CatalogueCase


class CatalogueTests(CatalogueCase):
    def test_create_product_and_audit(self):
        response = self.client.post(reverse('inventory_product_create'), self.product_data())
        self.assertEqual(response.status_code, 302)
        obj = Product.objects.get(company=self.company, sku='NEW-2')
        self.assertEqual(obj.name, 'New product')
        self.assertTrue(AuditEvent.objects.filter(company=self.company, event='INVENTORY_CREATE', object_id=str(obj.pk)).exists())
        self.assertContains(self.client.get(response.url), 'New product')

    def test_duplicate_sku_and_invalid_fields(self):
        for data in (self.product_data(sku=' local-1 '), self.product_data(track_expiry='on'), self.product_data(gst_rate='101'), self.product_data(hsn_code='abc')):
            response = self.client.post(reverse('inventory_product_create'), data)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].errors)
        self.assertEqual(Product.objects.filter(company=self.company).count(), 1)

    def test_category_and_unit_create_and_edit(self):
        r = self.client.post(reverse('inventory_category_create'), {'name': 'Child', 'code': 'child', 'parent': self.cat.pk})
        self.assertEqual(r.status_code, 302)
        child = ProductCategory.objects.get(company=self.company, code='CHILD')
        self.assertEqual(child.parent_id, self.cat.pk)
        r = self.client.post(reverse('inventory_unit_create'), {'name': 'Kilogram', 'code': 'kg', 'allow_fractional': 'on'})
        self.assertEqual(r.status_code, 302)
        unit = UnitOfMeasure.objects.get(company=self.company, code='KG')
        self.assertTrue(unit.allow_fractional)
        r = self.client.post(reverse('inventory_unit_edit', args=[unit.pk]), {'name': 'Kilogram updated', 'code': 'KG', 'allow_fractional': 'on'})
        self.assertEqual(r.status_code, 302)
        unit.refresh_from_db()
        self.assertEqual(unit.name, 'Kilogram updated')

    def test_deactivation_guards_and_reactivation(self):
        self.client.post(reverse('inventory_category_deactivate', args=[self.cat.pk]))
        self.cat.refresh_from_db()
        self.assertTrue(self.cat.is_active)
        self.client.post(reverse('inventory_product_deactivate', args=[self.product.pk]))
        self.client.post(reverse('inventory_category_deactivate', args=[self.cat.pk]))
        self.cat.refresh_from_db()
        self.assertFalse(self.cat.is_active)
        self.client.post(reverse('inventory_product_reactivate', args=[self.product.pk]))
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_active)
        self.client.post(reverse('inventory_category_reactivate', args=[self.cat.pk]))
        self.client.post(reverse('inventory_product_reactivate', args=[self.product.pk]))
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_active)

    def test_search_and_filters(self):
        self.assertContains(self.client.get(reverse('inventory_product_list'), {'q': 'LOCAL-1'}), 'Local product')
        self.assertNotContains(self.client.get(reverse('inventory_product_list'), {'q': 'nonexistent'}), 'Local product')
