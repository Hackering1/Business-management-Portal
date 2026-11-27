from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from companies.decorators import company_required, roles_required
from companies.models import Membership
from invoices.models import Invoice
from .forms import InvoicePaymentForm
from .models import InvoicePayment
from .services import record_invoice_payment

@company_required
def payment_list(request):
    qs = InvoicePayment.objects.filter(
        company=request.active_company, invoice__company=request.active_company,
        invoice__client__company=request.active_company,
    ).select_related("invoice", "invoice__client", "received_by")
    if request.active_membership.role == Membership.Role.STAFF:
        qs = qs.filter(invoice__created_by=request.user)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(invoice__document_number__icontains=q) | Q(reference__icontains=q) | Q(invoice__client__name__icontains=q))
    page = Paginator(qs, 15).get_page(request.GET.get("page"))
    return render(request, "payments/list.html", {"page_obj": page, "query": q})

@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
def payment_create(request):
    form = InvoicePaymentForm(request.POST or None, company=request.active_company, initial={"invoice": request.GET.get("invoice")} if request.GET.get("invoice") else None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            payment = record_invoice_payment(invoice=data["invoice"], actor=request.user,
                payment_date=data["payment_date"], amount=data["amount"], method=data["method"],
                reference=data["reference"], notes=data["notes"], idempotency_key=data["idempotency_key"])
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, f"Payment of INR {payment.amount:,.2f} recorded.")
            return redirect("invoice_detail", pk=payment.invoice_id)
    invoice_id = str(form["invoice"].value() or "")
    invoice = None
    if invoice_id.isascii() and invoice_id.isdigit() and len(invoice_id) < 19:
        invoice = form.fields["invoice"].queryset.filter(pk=int(invoice_id)).first()
    return render(request, "payments/form.html", {"form": form, "invoice": invoice})
