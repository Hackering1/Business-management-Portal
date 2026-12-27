from django.conf import settings
from django.db import IntegrityError, models, transaction
from django.utils.text import slugify
from .branding_storage import BrandingStorage, branding_upload_name
from .constants import INDIAN_STATE_CHOICES

class Company(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending approval"
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspended"
    name = models.CharField(max_length=200)
    legal_name = models.CharField(max_length=250, blank=True)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    gstin = models.CharField(max_length=15, blank=True)
    state_code = models.CharField(max_length=2, choices=INDIAN_STATE_CHOICES, blank=True, default="", help_text="Indian GST state code used to determine intra-state or inter-state tax.")
    address = models.TextField(blank=True)
    logo = models.ImageField(upload_to=branding_upload_name, storage=BrandingStorage(), blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.slug:
            return super().save(*args, **kwargs)
        base = slugify(self.name)[:190] or "company"
        for attempt in range(5):
            slug, suffix = base, 1
            while Company.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                suffix += 1
                slug = f"{base}-{suffix}"
            self.slug = slug
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError as exc:
                constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", "")
                if constraint != "companies_company_slug_key" or attempt == 4:
                    raise
                self.slug = ""

    def __str__(self):
        return self.name

class Membership(models.Model):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Company Admin"
        MANAGER = "MANAGER", "Manager"
        STAFF = "STAFF", "Staff"
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.STAFF)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "company"], name="unique_user_company_membership")]

    def __str__(self):
        return f"{self.user} - {self.company} ({self.role})"


class CompanyOwnedModel(models.Model):
    """Abstract base for business records that must belong to exactly one company.

    Future client/vendor/document models should inherit from this model.
    Always scope reads and writes by request.active_company in their views/services.
    """
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="%(app_label)s_%(class)s_records")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class CompanyBranch(CompanyOwnedModel):
    """A company-specific billing identity, optionally linked to a stock warehouse."""
    class BillingStatus(models.TextChoices):
        PENDING = "PENDING", "GST registration pending confirmation"
        REGISTERED = "REGISTERED", "GST registered"
        UNREGISTERED = "UNREGISTERED", "Not GST registered"

    code = models.CharField(max_length=16)
    name = models.CharField(max_length=120)
    address = models.TextField()
    phone = models.CharField(max_length=80, blank=True)
    email = models.EmailField(blank=True)
    state_code = models.CharField(max_length=2, choices=INDIAN_STATE_CHOICES)
    gstin = models.CharField(max_length=15, blank=True)
    billing_status = models.CharField(max_length=12, choices=BillingStatus.choices, default=BillingStatus.PENDING)
    is_active = models.BooleanField(default=True)
    warehouse = models.OneToOneField("inventory.Warehouse", on_delete=models.SET_NULL, null=True, blank=True, related_name="billing_branch")

    class Meta:
        ordering = ["name", "pk"]
        constraints = [models.UniqueConstraint(fields=["company", "code"], name="unique_company_branch_code"),
                       models.UniqueConstraint(fields=["company", "id"], name="unique_company_branch_id")]

    def __str__(self):
        return f"{self.name} ({self.code})"

    def clean(self):
        import re
        from django.core.exceptions import ValidationError
        from .constants import is_valid_gstin
        self.code = (self.code or "").strip().upper()
        self.gstin = (self.gstin or "").strip().upper()
        errors = {}
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,15}", self.code):
            errors["code"] = "Use 1–16 letters, numbers or hyphens."
        if self.billing_status == self.BillingStatus.REGISTERED:
            if not is_valid_gstin(self.gstin) or self.gstin[:2] != self.state_code:
                errors["gstin"] = "A registered branch needs a valid GSTIN matching its state."
        elif self.gstin:
            errors["gstin"] = "Clear GSTIN unless the branch is confirmed as registered."
        if self.warehouse_id and (self.warehouse.company_id != self.company_id or (self.is_active and not self.warehouse.is_active)):
            errors["warehouse"] = "Select an active warehouse belonging to this company."
        if errors:
            raise ValidationError(errors)

    def billing_snapshot(self):
        return {
            "name": self.company.legal_name or self.company.name,
            "branch_name": self.name, "branch_code": self.code,
            "address": self.address, "phone": self.phone, "email": self.email,
            "gstin": self.gstin, "state_code": self.state_code,
            "billing_status": self.billing_status,
        }


class CompanyDocumentSettings(models.Model):
    """Company-scoped document presentation, defaults and numbering preferences."""
    class TemplateStyle(models.TextChoices):
        STANDARD = "STANDARD", "Standard"
        COMPACT = "COMPACT", "Compact"

    company = models.OneToOneField(Company, on_delete=models.CASCADE, related_name="document_settings")
    quotation_prefix = models.CharField(max_length=12, default="QT")
    purchase_order_prefix = models.CharField(max_length=12, default="PO")
    invoice_prefix = models.CharField(max_length=12, default="INV")
    number_padding = models.PositiveSmallIntegerField(default=6)
    template_style = models.CharField(max_length=12, choices=TemplateStyle.choices, default=TemplateStyle.STANDARD)
    accent_color = models.CharField(max_length=7, default="#172B4D", help_text="Hex color, for example #172B4D")
    show_logo = models.BooleanField(default=True)
    show_hsn_sac = models.BooleanField(default=True)
    show_gst_breakdown = models.BooleanField(default=True)
    footer_text = models.CharField(max_length=500, blank=True)
    quotation_default_terms = models.TextField(blank=True)
    purchase_order_default_terms = models.TextField(blank=True)
    invoice_default_terms = models.TextField(blank=True)
    bank_name = models.CharField(max_length=120, blank=True)
    bank_account_name = models.CharField(max_length=160, blank=True)
    bank_account_number = models.CharField(max_length=40, blank=True)
    bank_ifsc = models.CharField(max_length=20, blank=True)
    bank_branch = models.CharField(max_length=120, blank=True)
    quotation_website = models.URLField(blank=True)
    quotation_cin = models.CharField(max_length=32, blank=True)
    quotation_signatory = models.CharField(max_length=160, blank=True)
    quotation_designation = models.CharField(max_length=120, blank=True)
    quotation_place = models.CharField(max_length=120, blank=True)
    quotation_watermark = models.ImageField(upload_to=branding_upload_name, storage=BrandingStorage(), blank=True)
    quotation_signature = models.ImageField(upload_to=branding_upload_name, storage=BrandingStorage(), blank=True)
    quotation_seal = models.ImageField(upload_to=branding_upload_name, storage=BrandingStorage(), blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        from django.core.exceptions import ValidationError
        import re
        for field in ("quotation_prefix", "purchase_order_prefix", "invoice_prefix"):
            value = (getattr(self, field) or "").strip().upper()
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,11}", value):
                raise ValidationError({field: "Use 1–12 letters, numbers or hyphens; the first character must be alphanumeric."})
            setattr(self, field, value)
        configured_prefixes = [self.quotation_prefix, self.purchase_order_prefix, self.invoice_prefix]
        if len(set(configured_prefixes)) != len(configured_prefixes):
            raise ValidationError("Quotation, purchase-order and invoice prefixes must be different within a company.")
        if not 4 <= self.number_padding <= 10:
            raise ValidationError({"number_padding": "Number padding must be between 4 and 10 digits."})
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", self.accent_color or ""):
            raise ValidationError({"accent_color": "Enter a valid six-digit hex color, such as #172B4D."})

    def __str__(self):
        return f"Document settings — {self.company}"


class CompanyEmailSender(models.Model):
    """Optional sender for commercial documents in one company."""

    class Provider(models.TextChoices):
        GMAIL = "GMAIL", "Gmail"
        RESEND = "RESEND", "Custom domain (Resend)"

    company = models.OneToOneField(Company, on_delete=models.CASCADE, related_name="email_sender")
    provider = models.CharField(max_length=10, choices=Provider.choices)
    sender_email = models.EmailField()
    encrypted_credential = models.TextField(editable=False)
    updated_at = models.DateTimeField(auto_now=True)


class CompanyBrandingFile(models.Model):
    name = models.CharField(max_length=100, primary_key=True)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="branding_files")
    content = models.BinaryField(editable=False)
