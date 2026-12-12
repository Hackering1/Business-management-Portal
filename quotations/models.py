from django.db import models
from django.utils import timezone
from clients.models import Client
from companies.models import CompanyOwnedModel
from documents.models import FinancialDocument, FinancialDocumentItem
from enquiries.models import Enquiry


class Quotation(FinancialDocument):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        ISSUED = "ISSUED", "Issued"
        ACCEPTED = "ACCEPTED", "Accepted"
        REJECTED = "REJECTED", "Rejected"
        EXPIRED = "EXPIRED", "Expired"
        CANCELLED = "CANCELLED", "Cancelled"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="quotations")
    enquiry = models.ForeignKey(Enquiry, on_delete=models.SET_NULL, null=True, blank=True, related_name="quotations")
    enquiry_reference_number = models.CharField("Enquiry Ref No.", max_length=120, blank=True, default="")
    subject = models.CharField(max_length=220)
    valid_until = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)

    class Meta:
        ordering = ["-document_date", "-created_at"]
        constraints = [models.UniqueConstraint(fields=["company", "document_number"], name="unique_quotation_number_per_company")]
        indexes = [models.Index(fields=["company", "status", "document_date"])]

    def __str__(self):
        return self.document_number


class QuotationItem(FinancialDocumentItem):
    product = models.ForeignKey("inventory.Product", null=True, blank=True, on_delete=models.PROTECT)
    product_sku = models.CharField(max_length=64, blank=True, default="")
    quotation = models.ForeignKey(Quotation, on_delete=models.CASCADE, related_name="items")

    class Meta:
        ordering = ["id"]
