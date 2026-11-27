import csv
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import HttpResponseBadRequest, StreamingHttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from companies.decorators import company_required
from companies.models import Membership
from clients.models import Client
from enquiries.models import Enquiry, visible_enquiries
from invoices.models import Invoice
from payments.models import InvoicePayment
from purchase_orders.models import PurchaseOrder
from quotations.models import Quotation
from .forms import ReportFilterForm


def _report_dates(request):
    today = timezone.localdate()
    defaults = {"start_date": today.replace(day=1), "end_date": today}
    form = ReportFilterForm(request.GET or None, initial=defaults)
    if request.GET:
        if form.is_valid():
            start = form.cleaned_data.get("start_date") or defaults["start_date"]
            end = form.cleaned_data.get("end_date") or defaults["end_date"]
            return form, start, end
        return form, defaults["start_date"], defaults["end_date"]
    return form, defaults["start_date"], defaults["end_date"]


def _scoped_report_querysets(request, start, end):
    company = request.active_company
    invoices = Invoice.objects.filter(company=company, client__company=company, document_date__range=(start, end))
    quotations = Quotation.objects.filter(company=company, client__company=company, document_date__range=(start, end))
    purchase_orders = PurchaseOrder.objects.filter(company=company, vendor__company=company, document_date__range=(start, end))
    staff_user = request.user if request.active_membership.role == Membership.Role.STAFF else None
    enquiries = visible_enquiries(company, staff_user).filter(
        created_at__gte=timezone.make_aware(datetime.combine(start, time.min)),
    )
    if end < date.max:
        enquiries = enquiries.filter(
            created_at__lt=timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min)),
        )
    payments = InvoicePayment.objects.filter(company=company, invoice__company=company, payment_date__range=(start, end))
    if request.active_membership.role == Membership.Role.STAFF:
        invoices = invoices.filter(created_by=request.user)
        quotations = quotations.filter(created_by=request.user)
        purchase_orders = purchase_orders.filter(created_by=request.user)
        payments = payments.filter(invoice__created_by=request.user)
    return invoices, quotations, purchase_orders, enquiries, payments


def _build_report_context(request, form, start, end):
    invoices, quotations, purchase_orders, enquiries, payments = _scoped_report_querysets(request, start, end)
    issued_invoices = invoices.filter(status=Invoice.Status.ISSUED)
    invoice_totals = issued_invoices.aggregate(count=Count("id"), total=Sum("grand_total"))
    total_invoiced = invoice_totals["total"] or Decimal("0.00")
    invoice_ids = issued_invoices.values("pk")
    paid_for_invoice_cohort = InvoicePayment.objects.filter(company=request.active_company, invoice_id__in=invoice_ids)
    if request.active_membership.role == Membership.Role.STAFF:
        paid_for_invoice_cohort = paid_for_invoice_cohort.filter(invoice__created_by=request.user)
    paid_on_cohort = paid_for_invoice_cohort.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    outstanding = max(Decimal("0.00"), total_invoiced - paid_on_cohort)
    payments_total = payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    eligible_quotations = quotations.exclude(status=Quotation.Status.DRAFT)
    quotation_count = eligible_quotations.count()
    accepted_count = eligible_quotations.filter(status=Quotation.Status.ACCEPTED).count()
    conversion_rate = round((accepted_count / quotation_count) * 100, 1) if quotation_count else 0

    purchase_total = purchase_orders.filter(status__in=[PurchaseOrder.Status.ISSUED, PurchaseOrder.Status.ACKNOWLEDGED]).aggregate(total=Sum("grand_total"))["total"] or Decimal("0.00")
    monthly = list(issued_invoices.annotate(month=TruncMonth("document_date")).values("month").annotate(total=Sum("grand_total"), count=Count("id")).order_by("month"))
    max_month_total = max((row["total"] or Decimal("0.00") for row in monthly), default=Decimal("0.00"))
    for row in monthly:
        row["label"] = row["month"].strftime("%b %Y")
        row["bar_width"] = int((row["total"] or 0) / max_month_total * 100) if max_month_total else 0
    enquiry_status = list(enquiries.values("status").annotate(count=Count("id")).order_by("status"))
    enquiry_labels = dict(Enquiry.Status.choices)
    for row in enquiry_status:
        row["label"] = enquiry_labels.get(row["status"], row["status"].replace("_", " ").title())
    top_clients = list(
        # Client aggregation remains tied to the already scoped invoice cohort.
        Client.objects.filter(company=request.active_company)
        .annotate(invoice_total=Sum("invoices__grand_total", filter=Q(invoices__in=issued_invoices)))
        .filter(invoice_total__gt=0).order_by("-invoice_total")[:5]
    )
    return {
        "filter_form": form, "start_date": start, "end_date": end,
        "invoice_count": invoice_totals["count"] or 0, "total_invoiced": total_invoiced,
        "payments_received": payments_total, "outstanding": outstanding,
        "quotation_count": quotation_count, "accepted_quotations": accepted_count,
        "conversion_rate": conversion_rate, "purchase_total": purchase_total,
        "monthly_invoices": monthly, "enquiry_status": enquiry_status, "top_clients": top_clients,
        "enquiry_count": enquiries.count(), "payment_count": payments.count(),
    }


@company_required
def report_dashboard(request):
    form, start, end = _report_dates(request)
    context = _build_report_context(request, form, start, end)
    return render(request, "reports/index.html", context)


def _safe_csv(value):
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r")):
        return "'" + text
    return text


class _CSVRow:
    def write(self, value):
        return value


def _invoice_csv_rows(invoices):
    writer = csv.writer(_CSVRow())
    yield "\ufeff"
    yield writer.writerow([
        "Invoice number", "Invoice date", "Due date", "Client", "Status",
        "Payment status", "Grand total (INR)", "Amount paid (INR)", "Outstanding (INR)",
    ])
    for invoice in invoices.iterator(chunk_size=1000):
        yield writer.writerow([
            _safe_csv(invoice.document_number), invoice.document_date.isoformat(),
            invoice.due_date.isoformat() if invoice.due_date else "", _safe_csv(invoice.client.name),
            invoice.get_status_display(), invoice.payment_status, f"{invoice.grand_total:.2f}",
            f"{invoice.amount_paid:.2f}", f"{invoice.outstanding_amount:.2f}",
        ])


@company_required
@never_cache
def invoice_report_csv(request):
    form, start, end = _report_dates(request)
    if request.GET and not form.is_valid():
        return HttpResponseBadRequest("Please provide a valid date range.")
    invoices, _, _, _, _ = _scoped_report_querysets(request, start, end)
    invoices = invoices.select_related("client").annotate(
        payment_total=Sum("payments__amount", filter=Q(payments__company=request.active_company)),
    ).order_by("document_date", "document_number")
    response = StreamingHttpResponse(_invoice_csv_rows(invoices), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="bizsuite-invoices-{start:%Y%m%d}-{end:%Y%m%d}.csv"'
    return response
