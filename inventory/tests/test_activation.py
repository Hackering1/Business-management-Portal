from django.urls import reverse
from inventory.models import InventorySettings, Product
from documents.models import AuditEvent
from .helpers import CatalogueCase


class ActivationTests(CatalogueCase):
    def test_missing_setting_is_disabled_and_get_does_not_create(self):
        InventorySettings.objects.filter(company=self.company).delete()
        self.assertEqual(self.client.get(reverse('inventory_product_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('inventory_settings')).status_code, 200)
        self.assertFalse(InventorySettings.objects.filter(company=self.company).exists())
        self.assertNotContains(self.client.get(reverse('inventory_settings')), 'href="/inventory/products/"')

    def test_toggle_retains_products_and_is_company_specific(self):
        self.assertEqual(self.client.post(reverse('inventory_settings'), {}).status_code, 302)
        self.assertEqual(self.client.get(reverse('inventory_product_list')).status_code, 403)
        self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())
        self.assertTrue(InventorySettings.objects.get(company=self.other).is_enabled)
        self.client.post(reverse('inventory_settings'), {'is_enabled': 'on'})
        self.assertContains(self.client.get(reverse('inventory_product_list')), 'Local product')
        self.assertEqual(AuditEvent.objects.filter(company=self.company, event='INVENTORY_ACTIVATION').count(), 2)
