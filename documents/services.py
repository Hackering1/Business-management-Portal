
from contextlib import contextmanager
from decimal import Decimal, ROUND_HALF_UP
import logging
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from companies.models import Company, CompanyDocumentSettings
from .constants import DOCUMENT_TYPES
from .models import DocumentHistory, DocumentSequence

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
logger = logging.getLogger(__name__)


def money(value):
    return Decimal(str(value or 0)).quantize(
        CENT, rounding=ROUND_HALF_UP
    )


def financial_year(value=None):
    value = value or timezone.localdate()
    start_year = value.year if value.month >= 4 else value.year - 1
    end_year = (start_year + 1) % 100
    return f"{start_year}-{end_year:02d}"


@transaction.atomic
def next_document_number(
    company: Company,
    document_type: str,
    document_date=None
) -> str:
    """Allocate a sequence under a row lock; uniqueness is enforced by the database."""

    if document_type not in DOCUMENT_TYPES:
        raise ValueError("Unsupported document type.")

    year = financial_year(document_date)

    company_settings, _ = CompanyDocumentSettings.objects.get_or_create(
        company=company
    )

    prefix_field = {
        "QUOTATION": "quotation_prefix",
        "PURCHASE_ORDER": "purchase_order_prefix",
        "INVOICE": "invoice_prefix",
    }[document_type]

    company_settings.full_clean()

    prefix = (
        getattr(company_settings, prefix_field)
        or DOCUMENT_TYPES[document_type]
    )

    DocumentSequence.objects.get_or_create(
        company=company,
        document_type=document_type,
        financial_year=year,
        defaults={
            "prefix": prefix,
            "last_number": 0
        },
    )

    sequence = DocumentSequence.objects.select_for_update().get(
        company=company,
        document_type=document_type,
        financial_year=year,
    )

    # Prefix and padding are read at allocation time.
    # Changing settings affects only newly allocated numbers.
    # Already-issued document numbers remain untouched.

    sequence.prefix = prefix
    sequence.last_number += 1

    sequence.save(
        update_fields=["prefix", "last_number"]
    )

    # TechNext invoice numbering format:
    # TN/01/26-27
    # TN/02/26-27
    # TN/03/26-27

    if document_type == "INVOICE" and prefix == "TN":
        return f"{sequence.prefix}/{sequence.last_number:02d}/{year[2:]}"

    return (
        f"{sequence.prefix}/{year}/"
        f"{sequence.last_number:0{company_settings.number_padding}d}"
    )


def calculate_line_item(
    item,
    company_state_code: str,
    place_of_supply_state_code: str
):
    quantity = Decimal(item.quantity or 0)
    unit_price = Decimal(item.unit_price or 0)
    discount_percent = Decimal(item.discount_percent or 0)
    gst_rate = Decimal(item.gst_rate or 0)

    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")

    if (
        unit_price < 0
        or not (
            Decimal("0") <= discount_percent <= Decimal("100")
        )
        or not (
            Decimal("0") <= gst_rate <= Decimal("100")
        )
    ):
        raise ValueError(
            "Rate, discount or GST percentage is invalid."
        )

    gross = money(quantity * unit_price)

    discount = money(
        gross * discount_percent / Decimal("100")
    )

    taxable = money(gross - discount)

    cgst = sgst = igst = ZERO

    if gst_rate:

        if not company_state_code or not place_of_supply_state_code:
            raise ValueError(
                "Set the company's state code and the document's "
                "place of supply before applying GST."
            )

        tax = money(
            taxable * gst_rate / Decimal("100")
        )

        if company_state_code == place_of_supply_state_code:
            cgst = money(tax / 2)
            sgst = money(tax - cgst)
        else:
            igst = tax

    item.taxable_amount = taxable
    item.cgst_amount = cgst
    item.sgst_amount = sgst
    item.igst_amount = igst

    item.line_total = money(
        taxable + cgst + sgst + igst
    )

    return {
        "gross": gross,
        "discount": discount,
        "taxable": taxable,
        "cgst": cgst,
        "sgst": sgst,
        "igst": igst,
        "tax": money(cgst + sgst + igst),
        "total": item.line_total,
    }


@transaction.atomic
def recalculate_document(document, items):

    totals = {
        key: ZERO
        for key in (
            "subtotal",
            "discount_total",
            "taxable_total",
            "cgst_total",
            "sgst_total",
            "igst_total",
            "tax_total",
            "grand_total",
        )
    }

    items = list(items)

    from .branches import tax_origin
    for item in items:

        line = calculate_line_item(
            item,
            tax_origin(document, item),
            document.place_of_supply_state_code
        )

        _validate_amount_fields(
            item,
            (
                "taxable_amount",
                "cgst_amount",
                "sgst_amount",
                "igst_amount",
                "line_total",
            )
        )

        totals["subtotal"] += line["gross"]
        totals["discount_total"] += line["discount"]
        totals["taxable_total"] += line["taxable"]
        totals["cgst_total"] += line["cgst"]
        totals["sgst_total"] += line["sgst"]
        totals["igst_total"] += line["igst"]
        totals["tax_total"] += line["tax"]
        totals["grand_total"] += line["total"]

    for key, value in totals.items():
        setattr(document, key, money(value))

    _validate_amount_fields(document, totals)

    for item in items:
        item.save(
            update_fields=[
                "taxable_amount",
                "cgst_amount",
                "sgst_amount",
                "igst_amount",
                "line_total",
            ]
        )

    document.save(
        update_fields=list(totals) + ["updated_at"]
    )

    return totals


def _validate_amount_fields(instance, names):

    for name in names:

        field = instance._meta.get_field(name)

        try:
            field.run_validators(
                getattr(instance, name)
            )

        except ValidationError as exc:
            raise ValueError(
                f"{field.verbose_name.capitalize()} "
                "exceeds the supported amount."
            ) from exc


def record_history(
    document,
    actor,
    action,
    description=""
):

    detail = (
        description
        or getattr(document, "document_number", None)
        or getattr(document, "enquiry_number", str(document.pk))
    )

    history = DocumentHistory.objects.create(
        company=document.company,
        content_type=ContentType.objects.get_for_model(
            document.__class__
        ),
        object_id=document.pk,
        action=action,
        description=detail,
        actor=actor,
    )

    # Mirror existing financial-document history
    # into the unified company audit log.

    record_audit(
        company=document.company,
        actor=actor,
        event=action,
        obj=document,
        description=detail,
    )

    return history


@transaction.atomic
def store_document_pdf(
    document,
    actor,
    document_type,
    pdf_bytes
):

    from django.core.files.base import ContentFile
    from django.contrib.contenttypes.models import ContentType
    from .models import DocumentAttachment

    number = (
        getattr(document, "document_number", None)
        or getattr(document, "enquiry_number", "DOCUMENT")
    )

    filename = f"{number.replace('/', '-')}.pdf"

    attachment = DocumentAttachment(
        company=document.company,
        content_type=ContentType.objects.get_for_model(
            document.__class__
        ),
        object_id=document.pk,
        document_type=document_type,
        original_filename=filename,
        generated_by=actor,
    )

    attachment.file.save(
        filename,
        ContentFile(pdf_bytes),
        save=False
    )

    # Blob and attachment are both committed or rolled back by the same
    # transaction; a failed document issue must not leave an orphan PDF.
    attachment.save()
    return attachment


@contextmanager
def cleanup_failed_pdf():

    attachment = None

    def store(*args):

        nonlocal attachment

        attachment = store_document_pdf(*args)

        return attachment

    try:
        yield store

    except Exception:

        if attachment is not None:

            try:
                attachment.file.delete(save=False)

            except OSError:
                logger.warning(
                    "Could not clean up PDF for attachment %s.",
                    attachment.pk
                )

        raise


def record_audit(
    *,
    company,
    actor,
    event,
    obj=None,
    object_id=None,
    description,
    request=None
):
    """Persist a concise company-scoped audit event; never store secrets or form payloads."""

    from .models import AuditEvent

    ip_address = None

    if request is not None:

        from accounts.network import client_ip
        from django.core.validators import validate_ipv46_address

        candidate = client_ip(request)

        try:
            validate_ipv46_address(candidate)
            ip_address = candidate

        except Exception:
            ip_address = None

    return AuditEvent.objects.create(
        company=company,
        actor=actor,
        event=event,
        object_type=obj._meta.label if obj is not None else "",
        object_id=str(
            object_id
            or (obj.pk if obj is not None else "")
            or ""
        ),
        description=str(description)[:500],
        ip_address=ip_address,
    )
