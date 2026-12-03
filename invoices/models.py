from decimal import Decimal
from django.db import models
from django.db.models import Q, Sum
from django.utils import timezone
from clients.models import Client
from documents.models import FinancialDocument, FinancialDocumentItem
from quotations.models import Quotation


class Invoice(FinancialDocument):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        ISSUED = "ISSUED", "Issued"
        CANCELLED = "CANCELLED", "Cancelled"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="invoices")
    quotation = models.ForeignKey(Quotation, on_delete=models.PROTECT, null=True, blank=True, related_name="invoices")
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)

    class Meta:
        ordering = ["-document_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["company", "document_number"], name="unique_invoice_number_per_company"),
            models.UniqueConstraint(fields=["quotation"], condition=Q(quotation__isnull=False), name="unique_invoice_per_quotation"),
        ]
        indexes = [models.Index(fields=["company", "status", "document_date"])]

    def __str__(self):
        return self.document_number

    @property
    def amount_paid(self):
        if hasattr(self, "payment_total"):
            return self.payment_total or Decimal("0.00")
        return self.payments.filter(company_id=self.company_id).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    @property
    def outstanding_amount(self):
        if self.status != self.Status.ISSUED:
            return Decimal("0.00")
        return max(Decimal("0.00"), self.grand_total - self.amount_paid)

    @property
    def payment_status(self):
        if self.status == self.Status.CANCELLED:
            return "Cancelled"
        if self.status != self.Status.ISSUED:
            return "Not due"
        paid = self.amount_paid
        if self.grand_total <= 0 or paid >= self.grand_total:
            return "Paid"
        if paid > 0:
            return "Partially paid"
        if self.due_date and self.due_date < timezone.localdate():
            return "Overdue"
        return "Unpaid"


class InvoiceItem(FinancialDocumentItem):
    product = models.ForeignKey("inventory.Product", null=True, blank=True, on_delete=models.PROTECT)
    product_sku = models.CharField(max_length=64, blank=True, default="")
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="items")

    class Meta:
        ordering = ["id"]
