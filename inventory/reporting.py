"""Warehouse-scoped reports and exports for posted stock activity."""
import csv
from datetime import timedelta
from operator import attrgetter

from django.core.paginator import Paginator
from django.db.models import Count, F, Q, Sum
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from invoices.models import Invoice, InvoiceItem
from purchase_orders.models import PurchaseOrder, PurchaseOrderItem
from reports.csv import CSVRow, safe_csv_cell

from .models import ProductionOrder, StockBalance
from .operations import ZERO, access_locations, accessible_documents, active_manufacturing, in_transit_lines


def _sum_lines(scope, *kinds, field='quantity'):
    return Sum(f'stockline__{field}', filter=scope & Q(stockline__document__kind__in=kinds), default=ZERO)


def _purchase_receipts(company, scope):
    rows = PurchaseOrderItem.objects.filter(
        purchase_order__company=company, product__company=company,
        purchase_order__status__in=(PurchaseOrder.Status.ISSUED, PurchaseOrder.Status.ACKNOWLEDGED),
    ).select_related('purchase_order', 'product').annotate(
        received=_sum_lines(scope, 'GRN'),
        damaged=_sum_lines(scope, 'GRN', field='damaged'),
        rejected=_sum_lines(scope, 'GRN', field='rejected'),
        returned=_sum_lines(scope, 'SUPPLIER_RETURN'),
    ).order_by('-purchase_order__document_date', '-purchase_order_id', '-pk')
    return rows, ('Purchase order', 'SKU', 'Ordered', 'Accepted', 'Damaged', 'Rejected', 'Returned'), (
        'purchase_order.document_number', 'product.sku', 'quantity', 'received', 'damaged', 'rejected', 'returned',
    )


def _sales_fulfillment(company, scope):
    dispatched = _sum_lines(scope, 'DISPATCH')
    rows = InvoiceItem.objects.filter(
        invoice__company=company, product__company=company, invoice__status=Invoice.Status.ISSUED,
    ).select_related('invoice', 'product').annotate(
        reserved=_sum_lines(scope, 'RESERVE') - _sum_lines(scope, 'RELEASE') - dispatched,
        dispatched=dispatched,
        returned=_sum_lines(scope, 'SALES_RETURN'),
    ).order_by('-invoice__document_date', '-invoice_id', '-pk')
    return rows, ('Invoice', 'SKU', 'Invoiced', 'Reserved', 'Dispatched', 'Returned'), (
        'invoice.document_number', 'product.sku', 'quantity', 'reserved', 'dispatched', 'returned',
    )


def _production_output(company, scope, locations):
    rows = ProductionOrder.objects.filter(
        company=company, storage__in=locations, wip__in=locations,
    ).select_related('bom__product').annotate(
        received=_sum_lines(scope, 'OUTPUT'),
    ).order_by('-created_at', '-pk')
    return rows, ('Order', 'Product', 'Planned', 'Received', 'Status'), (
        'reference', 'bom.product.sku', 'quantity', 'received', 'status',
    )


def _csv_response(name, headers, rows):
    writer = csv.writer(CSVRow())

    def stream():
        yield writer.writerow(headers)
        for row in rows:
            yield writer.writerow(safe_csv_cell(value) if isinstance(value, str) else value for value in row)

    response = StreamingHttpResponse(stream(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="inventory-{name}.csv"'
    return response


def _stock_rows(balances):
    for balance in balances.iterator(chunk_size=500):
        yield (balance.product.sku, str(balance.location), str(balance.batch or ''), balance.condition,
               balance.quantity, balance.reserved, balance.available, balance.value)


@never_cache
def inventory_report(request):
    company = request.active_company
    locations = access_locations(request)
    documents = accessible_documents(request)
    manufacturing = active_manufacturing(company)
    report = request.GET.get('report', 'stock')
    export = request.GET.get('format') == 'csv'
    context = {'report': report, 'manufacturing': manufacturing}

    if report == 'stock':
        balances = StockBalance.objects.filter(company=company, location__in=locations, quantity__gt=0)
        scoped_balances = balances.select_related('product', 'location__warehouse', 'batch', 'batch__product')
        if export:
            headers = ('SKU', 'Warehouse location', 'Batch', 'Condition', 'Quantity', 'Reserved', 'Available', 'Operational value INR')
            return _csv_response('stock', headers, _stock_rows(scoped_balances.order_by('product__sku', 'location_id', 'batch_id', 'pk')))
        transit = in_transit_lines(company, document__in=documents).select_related('document', 'product', 'destination__warehouse').annotate(
            remaining_quantity=F('quantity') - F('settled_quantity'),
            remaining_value=F('posted_value') - F('settled_value'),
        ).order_by('-document__posted_at', '-pk')
        expiry = scoped_balances.filter(batch__expires_on__lte=timezone.localdate() + timedelta(days=30))
        context.update(
            value=balances.aggregate(value=Sum('value', default=ZERO))['value'],
            transit=transit, expiry=expiry.order_by('batch__expires_on', 'pk'),
            stats=documents.filter(status='POSTED').values('kind').annotate(count=Count('id')).order_by('kind'),
        )
    else:
        scope = Q(stockline__company=company, stockline__document__in=documents, stockline__document__status='POSTED')
        if report == 'purchases':
            title = 'Purchase receipts'
            queryset, headers, fields = _purchase_receipts(company, scope)
        elif report == 'sales':
            title = 'Sales fulfillment'
            queryset, headers, fields = _sales_fulfillment(company, scope)
        elif report == 'production' and manufacturing:
            title = 'Manufacturing output'
            queryset, headers, fields = _production_output(company, scope, locations)
        else:
            raise Http404()
        values = attrgetter(*fields)
        if export:
            return _csv_response(report, headers, map(values, queryset.iterator(chunk_size=500)))
        page = Paginator(queryset, 25).get_page(request.GET.get('page'))
        context.update(title=title, headers=headers, rows=[values(record) for record in page], page=page)

    return render(request, 'inventory/operation_reports.html', context)
