from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from companies.models import CompanyOwnedModel

class InvoicePayment(CompanyOwnedModel):
    class Method(models.TextChoices):
        CASH = "CASH", "Cash"
        BANK_TRANSFER = "BANK_TRANSFER", "Bank transfer"
        UPI = "UPI", "UPI"
        CARD = "CARD", "Card"
        CHEQUE = "CHEQUE", "Cheque"
        OTHER = "OTHER", "Other"

    # Stable client-generated key makes a retried POST idempotent. Existing rows
    # remain NULL; PostgreSQL permits multiple NULL values in a unique column.
    idempotency_key = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    invoice = models.ForeignKey("invoices.Invoice", on_delete=models.PROTECT, related_name="payments")
    payment_date = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    method = models.CharField(max_length=20, choices=Method.choices, default=Method.BANK_TRANSFER)
    reference = models.CharField(max_length=120, blank=True, help_text="Transaction ID, cheque number or receipt reference")
    notes = models.TextField(blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="received_invoice_payments")

    class Meta:
        ordering = ["-payment_date", "-created_at"]
        indexes = [models.Index(fields=["company", "payment_date"])]

    def clean(self):
        super().clean()
        if self.invoice_id and self.company_id and self.invoice.company_id != self.company_id:
            raise ValidationError({"invoice": "Payment and invoice must belong to the same company."})
        if self.invoice_id and self.invoice.status != "ISSUED":
            raise ValidationError({"invoice": "Payments can only be recorded against issued invoices."})
        if self.amount is not None and self.amount <= Decimal("0"):
            raise ValidationError({"amount": "Payment amount must be greater than zero."})

    def __str__(self):
        return f"{self.invoice.document_number} · {self.amount}"
