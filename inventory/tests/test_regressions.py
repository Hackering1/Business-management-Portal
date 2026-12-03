from datetime import date
from decimal import Decimal
from django.urls import reverse
from clients.models import Client
from invoices.models import Invoice
from inventory.models import InventorySettings
from .helpers import CatalogueCase


class RegressionTests(CatalogueCase):
    def test_existing_workspace_and_financial_routes_with_inventory_disabled(self):
        InventorySettings.objects.filter(company=self.company).update(is_enabled=False)
        for route in ('dashboard', 'client_list', 'vendor_list', 'enquiry_list', 'quotation_list', 'purchase_order_list', 'invoice_list', 'payment_list', 'report_dashboard'):
            self.assertEqual(self.client.get(reverse(route)).status_code, 200, route)
        InventorySettings.objects.filter(company=self.company).update(is_enabled=True)
        self.assertContains(self.client.get(reverse('dashboard')), 'href="/inventory/products/"')

    def test_catalogue_price_edit_does_not_modify_existing_invoice(self):
        client = Client.objects.create(company=self.company, name='Customer')
        invoice = Invoice.objects.create(company=self.company, client=client, document_number='INV-TEST', document_date=date(2026, 1, 1), status='ISSUED', created_by=self.admin, grand_total=Decimal('42.00'))
        old = dict(Invoice.objects.filter(pk=invoice.pk).values().get())
        data = self.product_data(sku=self.product.sku, purchase_price='50', selling_price='90')
        self.assertEqual(self.client.post(reverse('inventory_product_edit', args=[self.product.pk]), data).status_code, 302)
        self.assertEqual(Invoice.objects.filter(pk=invoice.pk).values().get(), old)
