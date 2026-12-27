from django.urls import reverse
from django.db import connection
from django.test.utils import CaptureQueriesContext
from inventory.bulk_import import _preview

from core.testing import login
from documents.models import AuditEvent
from inventory.models import Product, ProductCategory
from .helpers import CatalogueCase


class BulkProductImportTests(CatalogueCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("inventory_product_import")
        self.header = "name,sku,category_code,unit_code,product_type\n"

    def preview(self, data, client=None):
        return (client or self.client).post(self.url, {"action": "preview", "catalogue": data})

    def consume(self, data, token, client=None):
        return (client or self.client).post(self.url, {"action": "import", "catalogue": data, "preview_token": token})

    def test_preview_import_skip_and_audit(self):
        data = self.header + "New product,NEW-2,EQ,NOS,SPARE\nLocal product,LOCAL-1,EQ,NOS,TRADING\n"
        response = self.preview(data)
        self.assertEqual(response.context["create_count"], 1)
        self.assertEqual(response.context["skip_count"], 1)
        self.assertEqual(Product.objects.filter(company=self.company).count(), 1)
        token = response.context["token"]
        self.assertTrue(token)
        response = self.consume(data, token)
        self.assertRedirects(response, reverse("inventory_product_list"))
        obj = Product.objects.get(company=self.company, sku="NEW-2")
        self.assertEqual(obj.category_id, self.cat.pk)
        self.assertEqual(obj.base_unit_id, self.unit.pk)
        self.assertIsNone(obj.purchase_price)
        self.assertIsNone(obj.selling_price)
        self.assertTrue(AuditEvent.objects.filter(company=self.company, object_id=str(obj.pk), event="INVENTORY_CREATE").exists())
        self.product.refresh_from_db()
        self.assertEqual(str(self.product.selling_price), "1500.00")
        self.assertEqual(Product.objects.filter(company=self.other).count(), 1)
        self.assertRedirects(self.consume(data, token), reverse("inventory_product_list"))
        self.assertEqual(Product.objects.filter(company=self.company).count(), 2)

    def test_invalid_row_and_duplicate_prevent_all_writes(self):
        for row in ("Invalid,X,EQ,OTHER,SPARE", "Conflicting,LOCAL-1,EQ,NOS,SPARE", "Duplicate,NEW-2,EQ,NOS,SPARE"):
            with self.subTest(row=row):
                data = self.header + "New product,NEW-2,EQ,NOS,SPARE\n" + row + "\n"
                result = self.preview(data)
                self.assertTrue(result.context["error_count"])
                self.assertFalse(result.context["token"])
                self.assertEqual(Product.objects.filter(company=self.company).count(), 1)

    def test_cross_tenant_reference_and_permissions(self):
        ProductCategory.objects.create(company=self.other, name="Foreign only", code="FOREIGN")
        data = self.header + "Invalid,NEW-2,FOREIGN,NOS,SPARE\n"
        self.assertEqual(self.preview(data).context["error_count"], 1)
        staff = login(self.staff, self.staff_membership)
        self.assertEqual(staff.get(self.url).status_code, 403)
        self.assertEqual(self.preview(data, staff).status_code, 403)

    def test_tampering_and_revalidation(self):
        data = self.header + "New product,NEW-2,EQ,NOS,SPARE\n"
        token = self.preview(data).context["token"]
        self.assertTrue(token)
        self.assertContains(self.consume(data.replace("New product", "Different"), token), "catalogue or workspace changed")
        self.cat.is_active = False
        self.cat.save(update_fields=["is_active"])
        response = self.consume(data, token)
        self.assertContains(response, "Nothing saved")
        self.assertEqual(Product.objects.filter(company=self.company).count(), 1)

    def test_tab_separated_and_same_name(self):
        data = "name\tsku\tcategory_code\tunit_code\tproduct_type\nNew product\tNEW-2\tEQ\tNOS\tSPARE\n"
        result = self.preview(data)
        self.assertEqual(result.context["create_count"], 1)
        self.assertTrue(result.context["token"])
        data = self.header + "Local product,NEW-3,EQ,NOS,TRADING\n"
        self.assertContains(self.preview(data), "product with this name and category already exists")

    def test_maximum_batch_has_bounded_queries_and_audit(self):
        data = self.header + "".join(
            f"Catalogue product {i},BATCH-{i},EQ,NOS,SPARE\n"
            for i in range(250)
        )
        # No database calls per row during the preview, even at maximum capacity.
        with self.assertNumQueries(3):
            rows, products = _preview(data, self.company)
        self.assertEqual(len(rows), 250)
        self.assertEqual(len(products), 250)
        token = self.preview(data).context["token"]
        self.assertTrue(token)
        with CaptureQueriesContext(connection) as queries:
            response = self.consume(data, token)
        self.assertLess(len(queries), 50, "Import must not issue queries for every product.")
        self.assertRedirects(response, reverse("inventory_product_list"))
        self.assertEqual(Product.objects.filter(company=self.company, sku__startswith="BATCH-").count(), 250)
        self.assertEqual(AuditEvent.objects.filter(company=self.company, event="INVENTORY_CREATE").count(), 250)
        self.assertFalse(Product.objects.filter(company=self.company, sku__startswith="BATCH-", purchase_price__isnull=False).exists())
        self.assertFalse(Product.objects.filter(company=self.company, sku__startswith="BATCH-", selling_price__isnull=False).exists())
        self.assertEqual(Product.objects.filter(company=self.other).count(), 1)

    def test_scalar_validators_and_cross_identifier_collision(self):
        self.product.product_code = "PRODUCT-CODE"
        self.product.save(update_fields=["product_code"])
        for name, sku in (("Invalid", "bad sku"), ("x" * 201, "GOOD-SKU"),
                          ("Invalid", "A" * 65), ("Invalid", "PRODUCT-CODE"),
                          ("Bad\x00name", "GOOD-SKU")):
            with self.subTest(name=name, sku=sku):
                result = self.preview(self.header + f"{name},{sku},EQ,NOS,SPARE\n")
                self.assertEqual(result.context["error_count"], 1)
                self.assertFalse(result.context["token"])
        self.assertEqual(Product.objects.filter(company=self.company).count(), 1)
