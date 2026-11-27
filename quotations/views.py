from django.contrib import messages
from django.db import transaction
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST
from companies.decorators import company_required, roles_required
from companies.models import Membership
from documents.crud import document_detail, document_form, document_list
from documents.services import record_history
from .forms import QuotationForm, QuotationItemFormSet
from .models import Quotation


@company_required
def quotation_list(request):
    return document_list(request, Quotation, "quotation", "Quotations", "client", "Client")


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.STAFF)
def quotation_create(request):
    return document_form(request, Quotation, QuotationForm, QuotationItemFormSet, "quotation", "Quotation", "QUOTATION")


@company_required
def quotation_detail(request, pk):
    return document_detail(request, Quotation, "quotation", "Quotation", pk)


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.STAFF)
def quotation_edit(request, pk):
    return document_form(request, Quotation, QuotationForm, QuotationItemFormSet, "quotation", "Quotation", "QUOTATION", pk)


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
@require_POST
def quotation_delete(request, pk):
    with transaction.atomic():
        obj = get_object_or_404(
            Quotation.objects.select_for_update(),
            pk=pk,
            company=request.active_company,
        )
        if obj.status != Quotation.Status.DRAFT:
            messages.error(request, "Only draft quotations can be deleted.")
        else:
            record_history(obj, request.user, "DELETED", f"Draft quotation {obj.document_number} deleted")
            obj.delete()
            messages.success(request, "Draft quotation deleted.")
    return redirect("quotation_list")


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
@require_POST
def quotation_set_status(request, pk, status):
    allowed = {Quotation.Status.ACCEPTED, Quotation.Status.REJECTED, Quotation.Status.CANCELLED}
    with transaction.atomic():
        obj = get_object_or_404(
            Quotation.objects.select_for_update(),
            pk=pk,
            company=request.active_company,
        )
        if obj.status != Quotation.Status.ISSUED or status not in allowed:
            messages.error(request, "This quotation status transition is not allowed.")
        elif status == Quotation.Status.ACCEPTED and obj.valid_until and obj.valid_until < timezone.localdate():
            messages.error(request, "This quotation has expired and can no longer be accepted.")
        else:
            obj.status = status
            obj.updated_by = request.user
            obj.save(update_fields=["status", "updated_by", "updated_at"])
            record_history(obj, request.user, "STATUS_CHANGED", f"Quotation status changed to {obj.get_status_display()}")
            messages.success(request, f"Quotation marked {obj.get_status_display().lower()}.")
    return redirect("quotation_detail", pk=obj.pk)

@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
@require_POST
def quotation_convert_to_invoice(request, pk):
    from django.core.exceptions import ValidationError
    from .conversion import convert_accepted_quotation_to_invoice
    get_object_or_404(Quotation, pk=pk, company=request.active_company, client__company=request.active_company)
    try:
        invoice = convert_accepted_quotation_to_invoice(quotation_id=pk, company=request.active_company, actor=request.user)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("quotation_detail", pk=pk)
    except ValueError as exc:
        # e.g. GST cannot be calculated because the company state code is not configured.
        messages.error(request, str(exc))
        return redirect("quotation_detail", pk=pk)
    messages.success(request, f"Created draft invoice {invoice.document_number} from this quotation.")
    return redirect("invoice_detail", pk=invoice.pk)
