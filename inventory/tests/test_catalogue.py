from django.urls import reverse
from core.testing import join, login, make_company
from companies.models import Membership
from documents.models import AuditEvent
from inventory.models import Product, ProductCategory, UnitOfMeasure
from .helpers import CatalogueCase


class CatalogueTests(CatalogueCase):
    def test_first_product_guides_setup_and_returns_after_each_master(self):
        fresh = make_company('Fresh inventory')
        client = login(self.admin, join(self.admin, fresh, Membership.Role.ADMIN))
        client.post(reverse('inventory_settings'), {'is_enabled': 'on'})
        add_product = reverse('inventory_product_create')
        category_setup = reverse('inventory_category_create') + '?setup=product'
        unit_setup = reverse('inventory_unit_create') + '?setup=product'
        response = client.get(add_product)
        self.assertContains(response, category_setup)
        self.assertContains(response, unit_setup)
        self.assertNotContains(response, 'Save product')
        response = client.post(category_setup, {'name': 'Spare parts', 'code': 'parts'}, follow=True)
        self.assertNotContains(response, category_setup)
        self.assertContains(response, unit_setup)
        response = client.post(unit_setup, {'name': 'Pieces', 'code': 'pcs'}, follow=True)
        self.assertContains(response, 'Save product')
        category = ProductCategory.objects.get(company=fresh)
        unit = UnitOfMeasure.objects.get(company=fresh)
        response = client.post(add_product, self.product_data(category=category.pk, base_unit=unit.pk, product_type='SPARE'))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Product.objects.filter(company=fresh, sku='NEW-2', product_type='SPARE').exists())

    def test_sku_and_product_code_share_the_workspace_lookup_namespace(self):
        self.product.product_code = 'PART-REF'
        self.product.save(update_fields=['product_code'])
        for updates, field in (({'sku': 'part-ref'}, 'sku'), ({'product_code': 'local-1'}, 'product_code')):
            response = self.client.post(reverse('inventory_product_create'), self.product_data(**updates))
            self.assertIn(field, response.context['form'].errors)
            self.assertContains(response, 'Another product already uses this value')
        self.other_product.product_code = 'FOREIGN-ONLY'
        self.other_product.save(update_fields=['product_code'])
        response = self.client.post(reverse('inventory_product_create'), self.product_data(sku='FOREIGN-ONLY'))
        self.assertEqual(response.status_code, 302)

    def test_legacy_ambiguous_code_has_a_clear_recovery_path(self):
        Product.objects.create(company=self.company, category=self.cat, base_unit=self.unit,
                               name='Other product', sku='ANOTHER', product_code=self.product.sku,
                               product_type='TRADING')
        scan_url = reverse('inventory_scan_line')
        self.assertEqual(self.client.get(scan_url, {'code': self.product.sku}).status_code, 409)
        self.assertContains(self.client.get(reverse('inventory_barcodes'), {'code': self.product.sku}),
                            'More than one product uses this code.')
        response = self.client.get(scan_url, {'code': f'INV:{self.company.pk}:{self.product.pk}'})
        self.assertEqual(response.json()['product'], self.product.pk)
        response = self.client.post(
            reverse('inventory_product_edit', args=[self.product.pk]),
            self.product_data(sku=self.product.sku, name='Edited legacy product'),
        )
        self.assertEqual(response.status_code, 302)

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
