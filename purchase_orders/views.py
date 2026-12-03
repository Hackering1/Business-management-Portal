from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST
from companies.decorators import company_required, roles_required
from companies.models import Membership
from documents.crud import document_detail, document_form, document_list
from .forms import PurchaseOrderForm, PurchaseOrderItemFormSet
from .models import PurchaseOrder


@company_required
def purchase_order_list(request):
    return document_list(request, PurchaseOrder, "purchase_order", "Purchase Orders", "vendor", "Vendor")


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.STAFF)
def purchase_order_create(request):
    return document_form(request, PurchaseOrder, PurchaseOrderForm, PurchaseOrderItemFormSet, "purchase_order", "Purchase Order", "PURCHASE_ORDER")


@company_required
def purchase_order_detail(request, pk):
    return document_detail(request, PurchaseOrder, "purchase_order", "Purchase Order", pk)


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.STAFF)
def purchase_order_edit(request, pk):
    return document_form(request, PurchaseOrder, PurchaseOrderForm, PurchaseOrderItemFormSet, "purchase_order", "Purchase Order", "PURCHASE_ORDER", pk)


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
@require_POST
def purchase_order_delete(request, pk):
    with transaction.atomic():
        obj = get_object_or_404(
            PurchaseOrder.objects.select_for_update(),
            pk=pk,
            company=request.active_company,
        )
        if obj.status != PurchaseOrder.Status.DRAFT:
            messages.error(request, "Only draft purchase orders can be deleted.")
        else:
            from documents.services import record_history
            record_history(obj, request.user, "DELETED", f"Draft purchase order {obj.document_number} deleted")
            obj.delete()
            messages.success(request, "Draft purchase order deleted.")
    return redirect("purchase_order_list")


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
@require_POST
def purchase_order_set_status(request, pk, status):
    from documents.services import record_history
    from inventory.operations import purchase_has_stock_history

    allowed_from = {
        PurchaseOrder.Status.ACKNOWLEDGED: {PurchaseOrder.Status.ISSUED},
        PurchaseOrder.Status.CANCELLED: {PurchaseOrder.Status.ISSUED, PurchaseOrder.Status.ACKNOWLEDGED},
    }
    with transaction.atomic():
        obj = get_object_or_404(
            PurchaseOrder.objects.select_for_update(),
            pk=pk,
            company=request.active_company,
        )
        if obj.status not in allowed_from.get(status, ()):
            messages.error(request, "This purchase order status transition is not allowed.")
        elif status == PurchaseOrder.Status.CANCELLED and purchase_has_stock_history(obj):
            messages.error(request, "Cancel any unposted receipts in Inventory first. Purchase orders with posted receipts cannot be cancelled here.")
        else:
            obj.status = status
            obj.updated_by = request.user
            obj.save(update_fields=["status", "updated_by", "updated_at"])
            record_history(obj, request.user, "STATUS_CHANGED", f"Purchase order status changed to {obj.get_status_display()}")
            messages.success(request, f"Purchase order marked {obj.get_status_display().lower()}.")
    return redirect("purchase_order_detail", pk=obj.pk)
