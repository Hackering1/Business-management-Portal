from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST
from companies.decorators import company_required, roles_required
from companies.models import Membership
from documents.crud import document_detail, document_form, document_list
from .forms import InvoiceForm, InvoiceItemFormSet
from .models import Invoice


@company_required
def invoice_list(request):
    return document_list(request, Invoice, "invoice", "Invoices", "client", "Client")


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.STAFF)
def invoice_create(request):
    return document_form(request, Invoice, InvoiceForm, InvoiceItemFormSet, "invoice", "Invoice", "INVOICE")


@company_required
def invoice_detail(request, pk):
    return document_detail(request, Invoice, "invoice", "Invoice", pk)


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.STAFF)
def invoice_edit(request, pk):
    return document_form(request, Invoice, InvoiceForm, InvoiceItemFormSet, "invoice", "Invoice", "INVOICE", pk)


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
@require_POST
def invoice_delete(request, pk):
    with transaction.atomic():
        obj = get_object_or_404(
            Invoice.objects.select_for_update(),
            pk=pk,
            company=request.active_company,
        )
        if obj.status != Invoice.Status.DRAFT:
            messages.error(request, "Only draft invoices can be deleted.")
        else:
            from documents.services import record_history
            record_history(obj, request.user, "DELETED", f"Draft invoice {obj.document_number} deleted")
            obj.delete()
            messages.success(request, "Draft invoice deleted.")
    return redirect("invoice_list")


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
@require_POST
def invoice_cancel(request, pk):
    from documents.services import record_history
    with transaction.atomic():
        obj = get_object_or_404(Invoice.objects.select_for_update(), pk=pk, company=request.active_company)
        if obj.status != Invoice.Status.ISSUED:
            messages.error(request, "Only issued invoices can be cancelled through this action.")
        elif __import__("inventory.operations",fromlist=["invoice_has_stock_history"]).invoice_has_stock_history(obj):
            messages.error(request, "Invoice has inventory activity. Resolve stock drafts, reservations and dispatch through Inventory; direct cancellation is blocked for posted history.")
        elif obj.payments.exists():
            messages.error(request, "An invoice with recorded payments cannot be cancelled. Resolve or refund payments through an approved accounting process first.")
        else:
            obj.status = Invoice.Status.CANCELLED
            obj.updated_by = request.user
            obj.save(update_fields=["status", "updated_by", "updated_at"])
            record_history(obj, request.user, "CANCELLED", f"Invoice {obj.document_number} cancelled; retain its financial history.")
            messages.success(request, "Invoice cancelled. Its original financial values remain preserved.")
    return redirect("invoice_detail", pk=obj.pk)
