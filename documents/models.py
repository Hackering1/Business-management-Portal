from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from pathlib import Path
from uuid import uuid4
from companies.models import Company, CompanyOwnedModel
from .constants import INDIAN_STATE_CHOICES
from .pdf_storage import DATABASE_PREFIX, DocumentPDFStorage


class DocumentSequence(models.Model):
    """A locked, company-specific counter for one document type and financial year."""
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="document_sequences")
    document_type = models.CharField(max_length=24)
    financial_year = models.CharField(max_length=7)
    prefix = models.CharField(max_length=12)
    last_number = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["company", "document_type", "financial_year"],
            name="unique_company_document_sequence_year",
        )]

    def __str__(self):
        return f"{self.company} · {self.document_type} · {self.financial_year}"


class FinancialDocument(CompanyOwnedModel):
    """Shared immutable-on-issue financial and audit fields for business documents."""
    branch = models.ForeignKey("companies.CompanyBranch", on_delete=models.PROTECT, null=True, blank=True, related_name="%(app_label)s_%(class)s_documents")
    branch_snapshot = models.JSONField(default=dict, blank=True, editable=False)
    document_number = models.CharField(max_length=40)
    document_date = models.DateField()
    place_of_supply_state_code = models.CharField(
        max_length=2, choices=INDIAN_STATE_CHOICES, blank=True,
        help_text="Required when GST is charged. Select the state where the supply is made.",
    )
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    discount_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    taxable_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cgst_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    sgst_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    igst_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    tax_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    grand_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    terms = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="%(app_label)s_%(class)s_created")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="%(app_label)s_%(class)s_updated")
    finalized_at = models.DateTimeField(null=True, blank=True)

    @property
    def billing_identity(self):
        if self.branch_id:
            # Fail closed: never substitute the company GSTIN/address for a branch.
            return self.branch_snapshot
        return {"name": self.company.legal_name or self.company.name,
                "address": self.company.address, "phone": self.company.phone,
                "email": self.company.email, "gstin": self.company.gstin,
                "state_code": self.company.state_code}

    @property
    def branch_without_gst(self):
        return bool(self.branch_id and self.branch_snapshot.get("billing_status") == "UNREGISTERED" and not self.tax_total)

    @property
    def branch_billing_pending(self):
        return bool(self.branch_id and self.branch_snapshot.get("billing_status") not in ("REGISTERED", "UNREGISTERED"))

    class Meta:
        abstract = True
        ordering = ["-document_date", "-created_at"]


class FinancialDocumentItem(models.Model):
    """Reusable line-item fields; totals are always recalculated server-side."""
    description = models.CharField(max_length=240)
    hsn_sac = models.CharField(max_length=12, blank=True, verbose_name="HSN/SAC")
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    unit = models.CharField(max_length=24, default="Nos", blank=True)
    unit_price = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    taxable_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cgst_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    sgst_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    igst_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    line_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    @property
    def tax_amount(self):
        return self.cgst_amount + self.sgst_amount + self.igst_amount

    class Meta:
        abstract = True
        ordering = ["id"]


class DocumentHistory(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="document_history")
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    document = GenericForeignKey("content_type", "object_id")
    action = models.CharField(max_length=32)
    description = models.CharField(max_length=255, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="document_history_events")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["company", "created_at"]), models.Index(fields=["content_type", "object_id"])]

    def __str__(self):
        return f"{self.action}: {self.description}"


def document_attachment_path(instance, filename):
    safe_name = Path(filename).name.replace(" ", "_")
    if not instance.company_id:
        raise ValueError("A company is required to store a PDF.")
    return f"{DATABASE_PREFIX}{instance.company_id}/{instance.document_type}/{uuid4().hex}_{safe_name}"


class DocumentPDFBlob(models.Model):
    """Private binary snapshot, stored transactionally with DocumentAttachment."""
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="document_pdf_blobs")
    name = models.CharField(max_length=255, unique=True)
    content = models.BinaryField(editable=False)
    created_at = models.DateTimeField(auto_now_add=True)


class DocumentAttachment(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="document_attachments")
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    document = GenericForeignKey("content_type", "object_id")
    document_type = models.CharField(max_length=24)
    file = models.FileField(upload_to=document_attachment_path, storage=DocumentPDFStorage(), max_length=255)
    original_filename = models.CharField(max_length=255)
    generated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="generated_document_files")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["company", "document_type", "created_at"]), models.Index(fields=["content_type", "object_id"])]

class DocumentEmailLog(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SENT = "SENT", "Submitted"
        FAILED = "FAILED", "Failed"
        UNCERTAIN = "UNCERTAIN", "Delivery unconfirmed"

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="document_email_logs")
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    document = GenericForeignKey("content_type", "object_id")
    document_type = models.CharField(max_length=24)
    submission_key = models.UUIDField(null=True, blank=True, editable=False)
    recipient = models.EmailField()
    cc = models.CharField(max_length=1000, blank=True)
    subject = models.CharField(max_length=255)
    body = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    error_message = models.TextField(blank=True)
    attachment_name = models.CharField(max_length=255)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="document_email_logs")
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["company", "created_at"]), models.Index(fields=["content_type", "object_id"])]
        constraints = [models.UniqueConstraint(
            fields=["company", "submission_key"], name="unique_company_email_submission",
        )]

    def __str__(self):
        return f"{self.document_type} email to {self.recipient} ({self.status})"


class AuditEvent(models.Model):
    """Company-scoped append-only activity record for operational changes."""
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="audit_events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_events")
    event = models.CharField(max_length=40)
    object_type = models.CharField(max_length=100, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    description = models.CharField(max_length=500)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["company", "created_at"]), models.Index(fields=["company", "event"]) ]

    def __str__(self):
        return f"{self.event}: {self.description}"
