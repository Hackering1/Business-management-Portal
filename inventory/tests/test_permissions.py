from django.test import Client
from django.urls import reverse
from core.testing import login
from inventory.models import Product
from .helpers import CatalogueCase


class PermissionTests(CatalogueCase):
    def test_staff_read_only_and_sensitive_price_hidden(self):
        c = login(self.staff, self.staff_membership)
        detail = c.get(reverse('inventory_product_detail', args=[self.product.pk]))
        self.assertContains(detail, 'Local product')
        self.assertNotContains(detail, 'Purchase price')
        self.assertNotContains(detail, '1234.56')
        self.assertNotContains(detail, '1,234.56')
        self.assertEqual(c.post(reverse('inventory_product_create'), self.product_data()).status_code, 403)
        self.assertEqual(c.post(reverse('inventory_settings'), {'is_enabled': 'on'}).status_code, 403)
        self.assertEqual(c.post(reverse('inventory_product_deactivate', args=[self.product.pk])).status_code, 403)
        Product.objects.filter(pk=self.product.pk).update(is_active=False)
        self.assertEqual(c.get(reverse('inventory_product_detail', args=[self.product.pk])).status_code, 404)

    def test_manager_can_edit_but_not_activate(self):
        c = login(self.manager, self.manager_membership)
        self.assertEqual(c.get(reverse('inventory_product_edit', args=[self.product.pk])).status_code, 200)
        self.assertEqual(c.get(reverse('inventory_settings')).status_code, 403)

    def test_authentication_csrf_and_read_only_get(self):
        self.assertEqual(Client().get(reverse('inventory_product_list')).status_code, 302)
        self.assertEqual(self.client.get(reverse('inventory_product_deactivate', args=[self.product.pk])).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.admin)
        session = csrf_client.session
        session['active_membership_id'] = self.admin_membership.pk
        session.save()
        self.assertEqual(csrf_client.post(reverse('inventory_product_deactivate', args=[self.product.pk])).status_code, 403)
