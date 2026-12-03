from django.core.exceptions import ValidationError
from companies.deletion import counts, purge
from companies.models import Company
from core.testing import make_company
from inventory.models import InventorySettings, Product
from .helpers import CatalogueCase


class RetentionTests(CatalogueCase):
    def test_catalogue_blocks_company_purge_and_is_counted(self):
        self.assertEqual(dict(counts(self.company))['Product'], 1)
        self.company.status = Company.Status.SUSPENDED
        self.company.save(update_fields=['status'])
        with self.assertRaises(ValidationError):
            purge(self.company)
        self.assertTrue(Company.objects.filter(pk=self.company.pk).exists())
        self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())

    def test_settings_only_does_not_block_existing_purge(self):
        company = make_company('Settings only', status=Company.Status.SUSPENDED)
        InventorySettings.objects.create(company=company, is_enabled=False)
        pk = company.pk
        purge(company)
        self.assertFalse(Company.objects.filter(pk=pk).exists())
