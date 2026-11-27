from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from documents.services import record_history
from invoices.models import Invoice
from .models import InvoicePayment

CENT = Decimal("0.01")
REPLAY_CONFLICT = "This payment submission key was already used for a different payment. Reopen the payment form before trying again."


def _replayed_payment(invoice, submission_key, payload):
    if submission_key is None:
        return None
    existing = InvoicePayment.objects.filter(company_id=invoice.company_id, idempotency_key=submission_key).first()
    if existing is not None:
        if existing.invoice_id != invoice.pk or any(getattr(existing, key) != value for key, value in payload.items()):
            raise ValidationError(REPLAY_CONFLICT)
    return existing


@transaction.atomic
def record_invoice_payment(*, invoice, actor, payment_date, amount, method, reference="", notes="", idempotency_key=None):
    try:
        amount = Decimal(str(amount)).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError("Enter a valid payment amount.") from exc
    if not amount.is_finite() or amount <= 0:
        raise ValidationError("Payment amount must be greater than zero.")
    payload = {
        "payment_date": payment_date or timezone.localdate(),
        "amount": amount,
        "method": method,
        "reference": reference,
        "notes": notes,
    }
    locked = Invoice.objects.select_for_update(of=("self",)).get(
        pk=invoice.pk, company_id=invoice.company_id, client__company_id=invoice.company_id,
    )
    existing = _replayed_payment(locked, idempotency_key, payload)
    if existing is not None:
        return existing
    if locked.status != Invoice.Status.ISSUED:
        raise ValidationError("Payments can only be recorded against issued invoices.")
    balance = locked.grand_total - locked.amount_paid
    if amount > balance:
        raise ValidationError(f"Payment exceeds the outstanding balance of INR {balance:,.2f}.")
    payment = InvoicePayment(
        company_id=locked.company_id, invoice=locked, received_by=actor,
        idempotency_key=idempotency_key, **payload,
    )
    # The unique UUID is arbitrated by PostgreSQL, including concurrent claims on distinct invoices.
    payment.full_clean(validate_unique=False)
    try:
        with transaction.atomic():
            payment.save()
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", "")
        if idempotency_key is None or constraint != "payments_invoicepayment_idempotency_key_key":
            raise
        existing = _replayed_payment(locked, idempotency_key, payload)
        if existing is not None:
            return existing
        raise ValidationError(REPLAY_CONFLICT) from exc
    record_history(locked, actor, "PAYMENT_RECEIVED", f"Received INR {amount:,.2f} ({payment.get_method_display()})")
    return payment
