from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from documents.constants import company_documents
from documents.services import next_document_number, recalculate_document, record_history
from invoices.models import Invoice, InvoiceItem
from .models import Quotation

@transaction.atomic
def convert_accepted_quotation_to_invoice(*, quotation_id, company, actor):
    quotation = company_documents(Quotation, "client", company).select_for_update(of=("self",)).get(pk=quotation_id)
    if quotation.status != Quotation.Status.ACCEPTED:
        raise ValidationError("Only accepted quotations can be converted to invoices.")
    existing = Invoice.objects.filter(company=company, quotation=quotation).first()
    if existing:
        raise ValidationError(f"This quotation has already been converted to invoice {existing.document_number}.")
    invoice = Invoice(
        company=company, client=quotation.client, quotation=quotation,
        branch_id=quotation.branch_id, branch_snapshot=quotation.branch_snapshot.copy(),
        document_number=next_document_number(company, "INVOICE", timezone.localdate()),
        document_date=timezone.localdate(), place_of_supply_state_code=quotation.place_of_supply_state_code,
        terms=quotation.terms, notes=quotation.notes, created_by=actor,
    )
    try:
        with transaction.atomic():
            invoice.save()
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", "")
        if constraint != "unique_invoice_per_quotation":
            raise
        raise ValidationError("An invoice has already been created from this quotation.") from exc
    for source in quotation.items.all():
        InvoiceItem.objects.create(
            invoice=invoice, product_id=source.product_id, product_sku=source.product_sku, description=source.description, hsn_sac=source.hsn_sac,
            quantity=source.quantity, unit=source.unit, unit_price=source.unit_price,
            discount_percent=source.discount_percent, gst_rate=source.gst_rate,
        )
    recalculate_document(invoice, invoice.items.all())
    record_history(invoice, actor, "CREATED_FROM_QUOTATION", f"Created from quotation {quotation.document_number}")
    record_history(quotation, actor, "CONVERTED_TO_INVOICE", f"Converted to draft invoice {invoice.document_number}")
    return invoice
