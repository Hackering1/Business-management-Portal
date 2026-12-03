from django.contrib import messages
from django.db import transaction
from django.core.paginator import Paginator
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from companies.decorators import company_required, roles_required
from companies.models import Membership
from core.views import save_master_form
from .forms import ClientForm
from .models import Client

@company_required
def client_list(request):
    qs = Client.objects.filter(company=request.active_company)
    query = request.GET.get("q", "").strip(); status = request.GET.get("status", "")
    if query: qs = qs.filter(Q(name__icontains=query)|Q(contact_person__icontains=query)|Q(email__icontains=query)|Q(phone__icontains=query)|Q(gstin__icontains=query))
    if status in {"active", "inactive"}: qs = qs.filter(is_active=(status == "active"))
    page = Paginator(qs.order_by("name"), 10).get_page(request.GET.get("page"))
    can_manage = request.active_membership.role in {Membership.Role.ADMIN, Membership.Role.MANAGER}
    return render(request, "records/list.html", {"page_obj":page,"query":query,"status_filter":status,"record_type":"Clients","list_url":"client_list","create_url":"client_create","detail_url":"client_detail","edit_url":"client_edit","delete_url":"client_delete","can_manage":can_manage})

@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
@transaction.atomic
def client_create(request):
    form = ClientForm(request.POST or None, company=request.active_company)
    if request.method == "POST" and form.is_valid():
        saved = save_master_form(request, form, record_type="Client", creating=True)
        if saved is not None:
            messages.success(request, "Client created successfully.")
            return redirect("client_detail", pk=saved.pk)
    return render(request,"records/form.html",{"form":form,"record_type":"Client","cancel_url":"client_list"})

@company_required
def client_detail(request,pk):
    obj=get_object_or_404(Client,pk=pk,company=request.active_company)
    can_manage=request.active_membership.role in {Membership.Role.ADMIN,Membership.Role.MANAGER}
    return render(request,"records/detail.html",{"object":obj,"record_type":"Client","list_url":"client_list","edit_url":"client_edit","delete_url":"client_delete","can_manage":can_manage})

@roles_required(Membership.Role.ADMIN,Membership.Role.MANAGER)
@transaction.atomic
def client_edit(request,pk):
    obj=get_object_or_404(Client,pk=pk,company=request.active_company); form=ClientForm(request.POST or None,instance=obj,company=request.active_company)
    if request.method == "POST" and form.is_valid():
        saved = save_master_form(request, form, record_type="Client", creating=False)
        if saved is not None:
            messages.success(request, "Client updated successfully.")
            return redirect("client_detail", pk=saved.pk)
    return render(request,"records/form.html",{"form":form,"record_type":"Client","cancel_url":"client_detail","cancel_pk":obj.pk})

@roles_required(Membership.Role.ADMIN,Membership.Role.MANAGER)
@require_POST
@transaction.atomic
def client_delete(request,pk):
    obj=get_object_or_404(Client,pk=pk,company=request.active_company)
    try:
        obj.delete()
    except ProtectedError:
        messages.error(request, "This client has linked business records. Mark it inactive to keep its enquiry, quotation and invoice history.")
        return redirect("client_detail", pk=obj.pk)
    from documents.services import record_audit
    record_audit(company=request.active_company, actor=request.user, event="CLIENT_DELETED", obj=obj, object_id=pk, description=f"Client deleted: {obj.name}", request=request)
    messages.success(request,"Client deleted successfully."); return redirect("client_list")
