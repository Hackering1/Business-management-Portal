from datetime import date
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_safe

from documents.crud import visible_documents
from django.shortcuts import render, redirect
from companies.models import Membership
from companies.decorators import company_required
from clients.models import Client
from vendors.models import Vendor
from enquiries.models import visible_enquiries
from quotations.models import Quotation
from purchase_orders.models import PurchaseOrder
from invoices.models import Invoice
from payments.models import InvoicePayment
from enquiries.models import Enquiry

@login_required
def home(request):
    if request.user.is_platform_admin:
        return redirect("platform_overview")
    if not request.active_company:
        return redirect("company_select")
    return redirect("dashboard")

@company_required
def dashboard(request):
    company = request.active_company
    staff_user = request.user if request.active_membership.role == Membership.Role.STAFF else None
    enquiries = visible_enquiries(company, staff_user)
    metrics = [
        {"label": "Clients", "count": Client.objects.filter(company=company).count(), "route": "client_list", "icon": "people"},
        {"label": "Vendors", "count": Vendor.objects.filter(company=company).count(), "route": "vendor_list", "icon": "truck"},
        {"label": "Enquiries", "count": enquiries.count(), "route": "enquiry_list", "icon": "inbox"},
    ]
    draft_counts = []
    recent = [
        _recent_record(enquiry, "Enquiry", "enquiry_detail", enquiry.enquiry_number, enquiry.title)
        for enquiry in enquiries.order_by("-updated_at", "-pk")[:6]
    ]
    for model, app_name, label, singular, icon in (
        (Quotation, "quotation", "Quotations", "Quotation", "file-earmark-text"),
        (PurchaseOrder, "purchase_order", "Purchase orders", "Purchase order", "bag-check"),
        (Invoice, "invoice", "Invoices", "Invoice", "receipt"),
    ):
        queryset = visible_documents(request, model, app_name)
        document_counts = dict(queryset.order_by().values_list("status").annotate(total=Count("pk")))
        metrics.append({"label": label, "count": sum(document_counts.values()), "route": f"{app_name}_list", "icon": icon})
        draft_counts.append({
            "label": f"{label} to review",
            "href": reverse(f"{app_name}_list") + "?status=DRAFT",
            "count": document_counts.get(model.Status.DRAFT, 0),
            "icon": icon,
        })
        party = "vendor" if app_name == "purchase_order" else "client"
        for record in queryset.select_related(party).order_by("-updated_at", "-pk")[:6]:
            recent.append(_recent_record(
                record, singular, f"{app_name}_detail", record.document_number, getattr(record, party).name
            ))
    recent.sort(key=lambda record: record["updated_at"], reverse=True)
    metrics_by_route = {metric["route"]: metric["count"] for metric in metrics}
    financials = _dashboard_financials(request, company)
    return render(request, "dashboard/index.html", {
        **financials,
        "company": company,
        "role": request.active_membership.get_role_display(),
        "metrics": metrics,
        "recent_records": recent[:6],
        "draft_counts": draft_counts,
        "can_manage": request.active_membership.role in {Membership.Role.ADMIN, Membership.Role.MANAGER},
        "client_count": metrics_by_route["client_list"],
        "vendor_count": metrics_by_route["vendor_list"],
        "enquiry_count": metrics_by_route["enquiry_list"],
        "quotation_count": metrics_by_route["quotation_list"],
        "purchase_order_count": metrics_by_route["purchase_order_list"],
        "invoice_count": metrics_by_route["invoice_list"],
        "company_count": Membership.objects.filter(
            user=request.user, is_active=True, company__status="ACTIVE",
            role__in=Membership.Role.values,
        ).count(),
    })


@company_required
@require_safe
def workspace_search(request):
    query = request.GET.get("q", "").strip()[:120]
    results = []
    if len(query) >= 2:
        company = request.active_company
        staff_user = request.user if request.active_membership.role == Membership.Role.STAFF else None
        matching_enquiries = visible_enquiries(company, staff_user).filter(
            Q(enquiry_number__icontains=query) | Q(title__icontains=query) | Q(client__name__icontains=query)
        ).select_related("client")
        for label, route, matches in (
            ("Clients", "client_detail", Client.objects.filter(company=company, name__icontains=query).order_by("name", "pk")),
            ("Vendors", "vendor_detail", Vendor.objects.filter(company=company, name__icontains=query).order_by("name", "pk")),
            ("Enquiries", "enquiry_detail", matching_enquiries.order_by("-updated_at", "-pk")),
        ):
            rows = [
                {"name": item.title if label == "Enquiries" else item.name,
                 "detail": item.enquiry_number if label == "Enquiries" else item.email,
                 "href": reverse(route, args=[item.pk])}
                for item in matches[:8]
            ]
            if rows:
                results.append({"label": label, "rows": rows})
        for model, slug, label, party in (
            (Quotation, "quotation", "Quotations", "client"),
            (PurchaseOrder, "purchase_order", "Purchase orders", "vendor"),
            (Invoice, "invoice", "Invoices", "client"),
        ):
            matching_documents = visible_documents(request, model, slug).filter(
                Q(document_number__icontains=query) | Q(**{f"{party}__name__icontains": query})
            ).select_related(party).order_by("-updated_at", "-pk")
            rows = [
                {"name": item.document_number, "detail": getattr(item, party).name,
                 "href": reverse(f"{slug}_detail", args=[item.pk])}
                for item in matching_documents[:8]
            ]
            if rows:
                results.append({"label": label, "rows": rows})
    return render(request, "dashboard/search.html", {"query": query, "groups": results})


def _recent_record(record, kind, route, number, description):
    return {
        "kind": kind,
        "url": reverse(route, args=[record.pk]),
        "number": number,
        "description": description,
        "status": record.status,
        "status_label": record.get_status_display(),
        "updated_at": record.updated_at,
    }


def save_master_form(request, form, *, record_type, creating):
    """Commit a validated client/vendor update and its audit event together."""
    from django.db import IntegrityError, transaction
    from documents.services import record_audit

    obj = form.save(commit=False)
    obj.company = request.active_company
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", "")
        if constraint != f"unique_{record_type.lower()}_gstin_per_company":
            raise
        form.add_error("gstin", f"A {record_type.lower()} with this GSTIN already exists in this company.")
        return None
    verb = "created" if creating else "updated"
    record_audit(
        company=request.active_company, actor=request.user, event=f"{record_type.upper()}_{verb.upper()}",
        obj=obj, description=f"{record_type} {verb}: {obj.name}", request=request,
    )
    return obj


ZERO = Decimal("0.00")


def _add_months(first_of_month, offset):
    index = first_of_month.year * 12 + first_of_month.month - 1 + offset
    return date(index // 12, index % 12 + 1, 1)


def _share(value, total):
    return int(round(value / total * 100)) if total else 0


def _dashboard_financials(request, company):
    """Financial summaries for the dashboard, computed from the caller's visible records only.

    Staff members see figures for documents they created; Admins and Managers see the
    whole workspace. Nothing here writes data or recalculates stored totals.
    """
    today = timezone.localdate()
    staff = request.active_membership.role == Membership.Role.STAFF
    invoices = visible_documents(request, Invoice, "invoice")
    quotations = visible_documents(request, Quotation, "quotation")
    purchase_orders = visible_documents(request, PurchaseOrder, "purchase_order")
    payments = InvoicePayment.objects.filter(company=company, invoice__company=company)
    if staff:
        payments = payments.filter(invoice__created_by=request.user)

    issued = invoices.filter(status=Invoice.Status.ISSUED)
    rows = list(
        issued.annotate(paid=Sum("payments__amount", filter=Q(payments__company=company)))
        .values("pk", "grand_total", "paid", "due_date", "client__name")
    )
    invoiced_total = sum((row["grand_total"] for row in rows), ZERO)
    outstanding_total = ZERO
    overdue_total = ZERO
    overdue_count = 0
    buckets = {"paid": [0, ZERO], "partial": [0, ZERO], "unpaid": [0, ZERO], "overdue": [0, ZERO]}
    by_client = {}
    for row in rows:
        paid = row["paid"] or ZERO
        balance = max(ZERO, row["grand_total"] - paid)
        outstanding_total += balance
        if row["grand_total"] <= 0 or paid >= row["grand_total"]:
            key = "paid"
        elif paid > 0:
            key = "partial"
        elif row["due_date"] and row["due_date"] < today:
            key = "overdue"
        else:
            key = "unpaid"
        if balance and row["due_date"] and row["due_date"] < today:
            overdue_total += balance
            overdue_count += 1
        buckets[key][0] += 1
        buckets[key][1] += balance if key != "paid" else row["grand_total"]
        if balance:
            by_client[row["client__name"]] = by_client.get(row["client__name"], ZERO) + balance
    top_debtors = sorted(by_client.items(), key=lambda item: item[1], reverse=True)[:5]

    payment_totals = payments.aggregate(total=Sum("amount"), count=Count("id"))
    payments_total = payment_totals["total"] or ZERO

    # Six-month invoiced vs collected series (oldest first, zero-filled).
    first = today.replace(day=1)
    months = [_add_months(first, offset) for offset in range(-5, 1)]
    invoiced_by_month = {
        row["month"]: row["total"] or ZERO
        for row in issued.order_by().filter(document_date__gte=months[0]).annotate(month=TruncMonth("document_date")).values("month").annotate(total=Sum("grand_total"))
    }
    collected_by_month = {
        row["month"]: row["total"] or ZERO
        for row in payments.order_by().filter(payment_date__gte=months[0]).annotate(month=TruncMonth("payment_date")).values("month").annotate(total=Sum("amount"))
    }
    peak = max([*invoiced_by_month.values(), *collected_by_month.values(), ZERO])
    series = []
    for month in months:
        invoiced = invoiced_by_month.get(month, ZERO)
        collected = collected_by_month.get(month, ZERO)
        series.append({
            "label": month.strftime("%b"), "full_label": month.strftime("%B %Y"),
            "invoiced": invoiced, "collected": collected,
            "invoiced_pct": _share(invoiced, peak), "collected_pct": _share(collected, peak),
        })

    quotation_counts = dict(quotations.order_by().values_list("status").annotate(n=Count("id")))
    pending_quotations = quotations.filter(status=Quotation.Status.ISSUED)
    pending_quotation_total = pending_quotations.aggregate(total=Sum("grand_total"))["total"] or ZERO
    quote_total = sum(quotation_counts.values())
    quotation_mix = [
        {"label": label, "count": quotation_counts.get(value, 0), "pct": _share(quotation_counts.get(value, 0), quote_total), "tone": tone}
        for value, label, tone in (
            (Quotation.Status.DRAFT, "Draft", "neutral"), (Quotation.Status.ISSUED, "Awaiting response", "info"),
            (Quotation.Status.ACCEPTED, "Accepted", "success"), (Quotation.Status.REJECTED, "Rejected", "danger"),
            (Quotation.Status.EXPIRED, "Expired", "warn"),
        ) if quotation_counts.get(value, 0)
    ]

    staff_user = request.user if staff else None
    enquiry_counts = dict(visible_enquiries(company, staff_user).order_by().values_list("status").annotate(n=Count("id")))
    enquiry_total = sum(enquiry_counts.values())
    enquiry_mix = [
        {"label": label, "count": enquiry_counts.get(value, 0), "pct": _share(enquiry_counts.get(value, 0), enquiry_total), "tone": tone}
        for value, label, tone in (
            (Enquiry.Status.NEW, "New", "info"), (Enquiry.Status.IN_PROGRESS, "In progress", "warn"),
            (Enquiry.Status.QUOTED, "Quoted", "neutral"), (Enquiry.Status.WON, "Won", "success"), (Enquiry.Status.LOST, "Lost", "danger"),
        ) if enquiry_counts.get(value, 0)
    ]

    po_open = purchase_orders.filter(status__in=[PurchaseOrder.Status.ISSUED, PurchaseOrder.Status.ACKNOWLEDGED]).aggregate(total=Sum("grand_total"), n=Count("id"))
    status_total = max(1, sum(bucket[0] for bucket in buckets.values()))
    receivable_mix = [
        {"label": label, "count": buckets[key][0], "amount": buckets[key][1], "pct": _share(buckets[key][0], status_total), "tone": tone}
        for key, label, tone in (("paid", "Paid", "success"), ("partial", "Partially paid", "info"), ("unpaid", "Unpaid", "neutral"), ("overdue", "Overdue", "danger"))
        if buckets[key][0]
    ]
    return {
        "dash": {
            "invoiced_total": invoiced_total, "issued_count": len(rows),
            "outstanding_total": outstanding_total, "overdue_total": overdue_total, "overdue_count": overdue_count,
            "payments_total": payments_total, "payments_count": payment_totals["count"] or 0,
            "pending_quotations": pending_quotations.count(), "pending_quotation_total": pending_quotation_total,
            "collection_rate": _share(invoiced_total - outstanding_total, invoiced_total) if invoiced_total else None,
            "po_open_total": po_open["total"] or ZERO, "po_open_count": po_open["n"] or 0,
            "series": series, "has_series": any(row["invoiced"] or row["collected"] for row in series),
            "receivable_mix": receivable_mix, "quotation_mix": quotation_mix, "enquiry_mix": enquiry_mix,
            "top_debtors": top_debtors, "scope_note": "Figures reflect documents you created." if staff else "",
        },
    }
