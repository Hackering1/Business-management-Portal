from django.db import models
from documents.models import FinancialDocument, FinancialDocumentItem
from vendors.models import Vendor


class PurchaseOrder(FinancialDocument):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        ISSUED = "ISSUED", "Issued"
        ACKNOWLEDGED = "ACKNOWLEDGED", "Acknowledged"
        CANCELLED = "CANCELLED", "Cancelled"

    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="purchase_orders")
    expected_delivery_date = models.DateField(null=True, blank=True)
    delivery_address = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)

    class Meta:
        ordering = ["-document_date", "-created_at"]
        constraints = [models.UniqueConstraint(fields=["company", "document_number"], name="unique_po_number_per_company")]
        indexes = [models.Index(fields=["company", "status", "document_date"])]

    def __str__(self):
        return self.document_number


class PurchaseOrderItem(FinancialDocumentItem):
    product = models.ForeignKey("inventory.Product", null=True, blank=True, on_delete=models.PROTECT)
    product_sku = models.CharField(max_length=64, blank=True, default="")
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="items")

    class Meta:
        ordering = ["id"]
