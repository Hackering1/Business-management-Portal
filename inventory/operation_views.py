"""Existing workspace views for the inventory operations module."""
from io import BytesIO
import csv
from decimal import Decimal
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q, Sum, F, Count
from django.http import FileResponse, HttpResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from django.utils import timezone
from reportlab.pdfgen import canvas
from reportlab.graphics.barcode import code128, qr
from reportlab.graphics.shapes import Drawing
from reportlab.graphics import renderPDF
from .models import (Product, Warehouse, WarehouseLocation, WarehouseAccess, ProductBatch, ProductUnit,
    StockDocument, StockLine, StockBalance, StockMovement, BillOfMaterial, BillOfMaterialItem, ProductionOrder)
from .operation_forms import (WarehouseForm,LocationForm,AccessForm,BatchForm,ConversionForm,HeaderForm,LineFormSet,BOMForm,ComponentFormSet,ProductionForm)
from .operations import (access_locations,access_warehouses,accessible_documents,active_manufacturing,posted,total,
                         create_document,transition_document,valid_qty,pending_inventory)
from .permissions import inventory_required, ADMIN, MANAGERS
from .services import catalogue_write,audit
from .selectors import can_manage
from companies.models import Membership

MASTER={
 'warehouses':(Warehouse,WarehouseForm,'Warehouses',['code','name','address','is_active']),
 'locations':(WarehouseLocation,LocationForm,'Warehouse locations',['warehouse','code','rack','shelf','bin','kind']),
 'access':(WarehouseAccess,AccessForm,'Warehouse access',['warehouse','membership']),
 'batches':(ProductBatch,BatchForm,'Batches',['product','number','supplier_reference','manufactured_on','expires_on']),
 'conversions':(ProductUnit,ConversionForm,'Unit conversions',['product','unit','factor']),
}

def error(request, exc):
    messages.error(request,' '.join(exc.messages) if isinstance(exc,ValidationError) else 'Database constraint rejected this change. Review identifiers and quantities.')

def manufacturing_gate(request):
    if not active_manufacturing(request.active_company):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied('Manufacturing is disabled.')

def page(request, qs):return Paginator(qs,25).get_page(request.GET.get('page'))

@inventory_required()
@require_GET
def master(request, kind):
    if kind not in MASTER:raise Http404()
    model,form,title,fields=MASTER[kind]
    if kind=='access' and request.active_membership.role!=ADMIN:return render(request,'403.html',status=403)
    if kind=='warehouses':qs=access_warehouses(request)
    elif kind=='locations':qs=access_locations(request)
    else:qs=model.objects.filter(company=request.active_company)
    rows=page(request,qs.order_by('pk'))
    data=[(obj,[getattr(obj,f) for f in fields]) for obj in rows]
    manage=can_manage(request) and (kind not in {'warehouses','locations','access'} or request.active_membership.role==ADMIN)
    return render(request,'inventory/operation_master.html',dict(title=title,kind=kind,fields=fields,rows=data,page_obj=rows,manage=manage))

@inventory_required(*MANAGERS)
@require_http_methods(['GET','POST'])
def master_add(request,kind,pk=None):
    if kind not in MASTER:raise Http404()
    model,form_class,title,fields=MASTER[kind]
    if kind in {'warehouses','locations','access'} and request.active_membership.role!=ADMIN:return render(request,'403.html',status=403)
    if pk is not None and kind not in {'warehouses','locations','batches','conversions'}:raise Http404()
    obj=get_object_or_404(model,company=request.active_company,pk=pk) if pk is not None else None
    form=form_class(request.POST or None,request=request,instance=obj)
    if request.method=='POST' and form.is_valid():
        try:
            with catalogue_write(request,roles=(ADMIN,) if kind in {'warehouses','locations','access'} else MANAGERS) as company:
                obj=form.save(commit=False);obj.company=company
                if pk is not None:
                    old=model.objects.select_for_update().get(company=company,pk=pk)
                    if kind=='warehouses' and old.code!=obj.code and WarehouseLocation.objects.filter(company=company,warehouse=old).exists():raise ValidationError('Warehouse code is locked once locations exist.')
                    if kind=='locations' and (old.warehouse_id!=obj.warehouse_id or old.code!=obj.code or old.kind!=obj.kind) and (StockLine.objects.filter(company=company).filter(Q(location=old)|Q(destination=old)).exists() or ProductionOrder.objects.filter(company=company).filter(Q(storage=old)|Q(wip=old)).exists()):raise ValidationError('Location identity is locked once operational references exist.')
                    if kind=='batches' and StockLine.objects.filter(company=company,batch=old).exists():raise ValidationError('Batch identity and expiry cannot be changed after a stock transaction references the batch.')
                    if kind=='conversions' and StockLine.objects.filter(company=company,product=old.product,entry_unit=old.unit).exists():raise ValidationError('Conversion already referenced by stock transactions. Define a new unit instead.')
                if isinstance(obj,WarehouseLocation) and obj.kind=='WIP' and not active_manufacturing(company):raise ValidationError('Enable manufacturing before creating WIP locations.')
                obj.full_clean();obj.save();audit(request,obj,'INVENTORY_MASTER_UPDATE' if pk is not None else 'INVENTORY_MASTER_CREATE',f'{title} record saved.')
            messages.success(request,'Record saved.');return redirect('inventory_operation_master',kind=kind)
        except (ValidationError,IntegrityError) as exc:error(request,exc)
    return render(request,'inventory/operation_form.html',dict(title=f'{"Edit" if pk is not None else "Add"} {title.lower()} record',form=form,back='inventory_operation_dashboard'))

@inventory_required(ADMIN)
@require_POST
def revoke_access(request,pk):
    with catalogue_write(request,roles=(ADMIN,)) as company:
        obj=get_object_or_404(WarehouseAccess,company=company,pk=pk);audit(request,obj,'INVENTORY_ACCESS_REVOKE','Warehouse access revoked.');obj.delete()
    return redirect('inventory_operation_master',kind='access')

@inventory_required()
@require_GET
def dashboard(request):
    balances=StockBalance.objects.filter(company=request.active_company,location__in=access_locations(request)).select_related('product','location','batch')
    today=timezone.localdate();available=balances.filter(condition='USABLE',location__kind='STORAGE').filter(Q(batch__isnull=True)|Q(batch__expires_on__isnull=True)|Q(batch__expires_on__gte=today))
    qs=accessible_documents(request)
    product_rows=Product.objects.filter(company=request.active_company,is_active=True).annotate(free=Sum(F('stockbalance__quantity')-F('stockbalance__reserved'),filter=Q(stockbalance__in=available)))
    low=[(p, p.free or 0) for p in product_rows if p.minimum_stock>0 and (p.free or 0)<p.minimum_stock]
    stats={'products':product_rows.count(),'warehouses':access_warehouses(request).count(),'pending':qs.filter(status__in=['DRAFT','APPROVED']).count(),'low':len(low)}
    return render(request,'inventory/operation_dashboard.html',dict(stats=stats,low=low[:30],recent=qs[:10],manufacturing=active_manufacturing(request.active_company)))

@inventory_required()
@require_GET
def stock(request):
    qs=StockBalance.objects.filter(company=request.active_company,location__in=access_locations(request)).select_related('product','location__warehouse','batch').filter(quantity__gt=0)
    q=request.GET.get('q','').strip()[:100]
    if q:qs=qs.filter(Q(product__sku__icontains=q)|Q(product__name__icontains=q)|Q(batch__number__icontains=q))
    if request.GET.get('warehouse','').isascii() and request.GET.get('warehouse','').isdigit() and len(request.GET.get('warehouse',''))<19:qs=qs.filter(location__warehouse_id=int(request.GET['warehouse']))
    return render(request,'inventory/stock.html',dict(page_obj=page(request,qs.order_by('product__sku','location_id','batch_id')),q=q,manage=can_manage(request)))

@inventory_required()
@require_GET
def ledger(request):
    qs=StockMovement.objects.filter(company=request.active_company,balance__location__in=access_locations(request)).select_related('balance__product','balance__location','line__document','balance__batch')
    return render(request,'inventory/ledger.html',dict(page_obj=page(request,qs),manage=can_manage(request)))

@inventory_required()
@require_GET
def documents(request):
    qs=accessible_documents(request)
    kind=request.GET.get('kind','');status=request.GET.get('status','');q=request.GET.get('q','').strip()[:100]
    if kind:qs=qs.filter(kind=kind)
    if status:qs=qs.filter(status=status)
    if q:qs=qs.filter(reference__icontains=q)
    return render(request,'inventory/stock_documents.html',dict(page_obj=page(request,qs),kinds=StockDocument._meta.get_field('kind').choices,kind=kind,status=status,q=q))

@inventory_required()
@require_http_methods(['GET','POST'])
def document_add(request):
    form=HeaderForm(request.POST or None,request=request)
    fs=LineFormSet(request.POST or None,queryset=StockLine.objects.none(),form_kwargs={'request':request},prefix='lines')
    if request.method=='POST' and form.is_valid() and fs.is_valid():
        try:doc=create_document(request,form,fs)
        except (ValidationError,IntegrityError) as exc:error(request,exc)
        else:messages.success(request,'Draft created; no stock changed.');return redirect('inventory_stock_document',pk=doc.pk)
    return render(request,'inventory/operation_form.html',dict(title='New stock transaction',form=form,formset=fs,back='inventory_stock_documents',stock_help=True))

@inventory_required()
@require_GET
def document(request,pk):
    doc=get_object_or_404(accessible_documents(request),pk=pk)
    lines=doc.lines.filter(company=request.active_company).select_related('product','location','destination','batch','source__document','po_item__purchase_order','invoice_item__invoice')
    return render(request,'inventory/stock_document.html',dict(doc=doc,lines=lines,manage=can_manage(request)))

@inventory_required(*MANAGERS)
@require_POST
def document_action(request,pk,action):
    try:transition_document(request,pk,action)
    except (ValidationError,IntegrityError) as exc:error(request,exc)
    else:messages.success(request,'Transaction status saved.')
    return redirect('inventory_stock_document',pk=pk)

@inventory_required(*MANAGERS)
@require_GET
def document_pdf(request,pk):
    doc=get_object_or_404(accessible_documents(request),pk=pk,status='POSTED');buf=BytesIO();c=canvas.Canvas(buf,pagesize=(595,842))
    def header():
        c.setFont('Helvetica-Bold',16);c.drawString(40,800,doc.get_kind_display()[:65]);c.setFont('Helvetica',10);c.drawString(40,780,str(request.active_company.name)[:85]);c.drawString(40,765,f'{doc.reference} / Posted {doc.posted_at:%Y-%m-%d}');return 730
    y=header()
    for line in doc.lines.select_related('product','location','destination','batch'):
        if y<85:c.showPage();y=header()
        c.drawString(40,y,f'{line.sku_snapshot} | {line.quantity} {line.unit_snapshot} | {line.location}'[:95]);y-=16
        c.drawString(45,y,f'Damaged {line.damaged} / Rejected {line.rejected} / Value {line.posted_value}'[:95]);y-=24
    c.save();buf.seek(0);return FileResponse(buf,content_type='application/pdf',as_attachment=True,filename=f'inventory-{doc.pk}.pdf')

@inventory_required()
@require_GET
def barcode_lookup(request):
    q=request.GET.get('code','').strip();batch=None
    if q.startswith('INV:'):
        parts=q.split(':')
        if len(parts)==3 and parts[1]==str(request.active_company.pk) and parts[2].isascii() and parts[2].isdigit() and len(parts[2])<19:
            return redirect('inventory_product_detail',pk=get_object_or_404(Product,company=request.active_company,pk=int(parts[2]),is_active=True).pk)
    if q.startswith('BAT:'):
        parts=q.split(':')
        if len(parts)==3 and parts[1]==str(request.active_company.pk) and parts[2].isascii() and parts[2].isdigit() and len(parts[2])<19:
            batch=get_object_or_404(ProductBatch,company=request.active_company,pk=int(parts[2]),product__is_active=True)
    products=Product.objects.filter(company=request.active_company,is_active=True)
    if q and not batch:products=products.filter(Q(sku__iexact=q)|Q(product_code__iexact=q))
    else:products=products.none()
    return render(request,'inventory/barcodes.html',dict(code=q,products=products,batch=batch))

@inventory_required()
@require_GET
def barcode_label(request,kind,pk):
    if kind not in ('product','batch'):raise Http404()
    if kind=='product':obj=get_object_or_404(Product,company=request.active_company,pk=pk,is_active=True);payload=f'INV:{obj.company_id}:{obj.pk}';label=obj.sku
    else:obj=get_object_or_404(ProductBatch,company=request.active_company,pk=pk,product__is_active=True);payload=f'BAT:{obj.company_id}:{obj.pk}';label=f'{obj.product.sku}/{obj.number}'
    buf=BytesIO();c=canvas.Canvas(buf,pagesize=(320,160));c.setFont('Helvetica-Bold',11);c.drawString(12,145,label[:48]);c.setFont('Helvetica',8);c.drawString(12,132,payload)
    code=code128.Code128(payload,barHeight=30,barWidth=.65);code.drawOn(c,12,85)
    widget=qr.QrCodeWidget(payload);x1,y1,x2,y2=widget.getBounds();d=Drawing(70,70,transform=[70/(x2-x1),0,0,70/(y2-y1),0,0]);d.add(widget);renderPDF.draw(d,c,12,10);c.save();buf.seek(0)
    return FileResponse(buf,content_type='application/pdf',as_attachment=True,filename=f'{kind}-{pk}-label.pdf')

@inventory_required(*MANAGERS)
@require_GET
def manufacturing(request):
    manufacturing_gate(request);company=request.active_company
    boms=BillOfMaterial.objects.filter(company=company).select_related('product').prefetch_related('components__product')
    orders=ProductionOrder.objects.filter(company=company,storage__in=access_locations(request),wip__in=access_locations(request)).select_related('bom__product','storage','wip')
    return render(request,'inventory/manufacturing.html',dict(boms=boms,orders=orders))

@inventory_required(*MANAGERS)
@require_http_methods(['GET','POST'])
def bom_add(request):
    manufacturing_gate(request);form=BOMForm(request.POST or None,request=request);fs=ComponentFormSet(request.POST or None,queryset=BillOfMaterialItem.objects.none(),form_kwargs={'request':request},prefix='lines')
    if request.method=='POST' and form.is_valid() and fs.is_valid():
        try:
            with catalogue_write(request) as company:
                manufacturing_gate(request);bom=form.save(commit=False);bom.company=company
                if bom.product.product_type not in {'FINISHED','SEMI_FINISHED'}:raise ValidationError('BOM output must be semi-finished or finished goods.')
                valid_qty(bom.product,bom.output_quantity);bom.full_clean();bom.save();seen=set()
                for f in fs:
                    if not f.cleaned_data or f.cleaned_data.get('DELETE'):continue
                    item=f.save(commit=False);item.company=company;item.bom=bom
                    if item.product_id==bom.product_id or item.product_id in seen:raise ValidationError('Duplicate or self-referencing component.')
                    valid_qty(item.product,item.quantity);item.full_clean();item.save();seen.add(item.product_id)
                if not seen:raise ValidationError('Add at least one component.')
                audit(request,bom,'INVENTORY_BOM_CREATE','BOM version created.')
            return redirect('inventory_manufacturing')
        except (ValidationError,IntegrityError) as exc:error(request,exc)
    return render(request,'inventory/operation_form.html',dict(title='Create BOM version',form=form,formset=fs,back='inventory_manufacturing'))

@inventory_required(*MANAGERS)
@require_POST
def bom_approve(request,pk):
    try:
        with catalogue_write(request) as company:
            manufacturing_gate(request);bom=get_object_or_404(BillOfMaterial,company=company,pk=pk)
            graph={}
            for row in BillOfMaterialItem.objects.filter(company=company).filter(Q(bom__is_approved=True)|Q(bom=bom)).select_related('bom'):
                graph.setdefault(row.bom.product_id,set()).add(row.product_id)
            def visit(node,path):
                if node in path:raise ValidationError('Circular BOM dependency detected.')
                for child in graph.get(node,()):visit(child,path|{node})
            visit(bom.product_id,set());bom.is_approved=True;bom.save(update_fields=['is_approved','updated_at']);audit(request,bom,'INVENTORY_BOM_APPROVE','BOM version approved.')
    except (ValidationError,IntegrityError) as exc:error(request,exc)
    return redirect('inventory_manufacturing')

@inventory_required(*MANAGERS)
@require_http_methods(['GET','POST'])
def production_add(request):
    manufacturing_gate(request);form=ProductionForm(request.POST or None,request=request)
    if request.method=='POST' and form.is_valid():
        try:
            with catalogue_write(request) as company:
                manufacturing_gate(request);obj=form.save(commit=False);obj.company=company
                if obj.storage.kind!='STORAGE' or obj.wip.kind!='WIP' or obj.storage.warehouse_id!=obj.wip.warehouse_id:raise ValidationError('Choose storage and WIP in the same warehouse.')
                valid_qty(obj.bom.product,obj.quantity);obj.full_clean();obj.save();audit(request,obj,'INVENTORY_PRODUCTION_CREATE','Production order created.')
            return redirect('inventory_manufacturing')
        except (ValidationError,IntegrityError) as exc:error(request,exc)
    return render(request,'inventory/operation_form.html',dict(title='Create production order',form=form,back='inventory_manufacturing'))

@inventory_required(*MANAGERS)
@require_POST
def production_action(request,pk,action):
    try:
        with catalogue_write(request) as company:
            manufacturing_gate(request);obj=get_object_or_404(ProductionOrder,company=company,pk=pk,storage__in=access_locations(request),wip__in=access_locations(request))
            if action=='approve' and obj.status=='DRAFT':
                if ProductionOrder.objects.filter(company=company,wip=obj.wip,status='APPROVED').exclude(pk=pk).exists() or StockBalance.objects.filter(company=company,location=obj.wip,quantity__gt=0).exists():raise ValidationError('WIP location must be empty and dedicated to this order.')
                obj.status='APPROVED'
            elif action=='cancel' and obj.status=='DRAFT':obj.status='CANCELLED'
            elif action=='complete' and obj.status=='APPROVED':
                if total(posted(company,production=obj,document__kind='OUTPUT'))!=obj.quantity:raise ValidationError('Complete planned output first.')
                if StockBalance.objects.filter(company=company,location=obj.wip,quantity__gt=0).exists():raise ValidationError('Reconcile remaining WIP materials first.')
                if total(posted(company,production=obj,document__kind='PROD_RESERVE'))!=total(posted(company,production=obj,document__kind__in=['PROD_RELEASE','MATERIAL_ISSUE'])):raise ValidationError('Release remaining material reservations first.')
                if StockLine.objects.filter(company=company,production=obj,document__status__in=['DRAFT','APPROVED']).exists():raise ValidationError('Resolve pending production transactions first.')
                obj.status='COMPLETE'
            else:raise ValidationError('Invalid production transition.')
            obj.save(update_fields=['status','updated_at']);audit(request,obj,'INVENTORY_PRODUCTION_STATUS',f'Production {obj.status}.')
    except (ValidationError,IntegrityError) as exc:error(request,exc)
    return redirect('inventory_manufacturing')

@inventory_required(*MANAGERS)
@require_GET
def report(request):
    company=request.active_company;locations=access_locations(request)
    qs=StockBalance.objects.filter(company=company,location__in=locations).select_related('product','location','batch').filter(quantity__gt=0)
    docs=accessible_documents(request);sent=posted(company,document__kind='TRANSFER_SEND',document__in=docs).select_related('product','location','destination')
    transit=[]
    for s in sent:
        follow=posted(company,source=s,document__kind__in=['TRANSFER_RECEIVE','TRANSFER_RETURN']);remaining=s.quantity-total(follow)
        if remaining:transit.append((s,remaining,s.posted_value-total(follow,'posted_value')))
    if request.GET.get('format')=='csv':
        response=HttpResponse(content_type='text/csv');response['Content-Disposition']='attachment; filename="inventory-stock.csv"';writer=csv.writer(response);writer.writerow(['SKU','Warehouse location','Batch','Condition','Quantity','Reserved','Available','Operational value INR'])
        def safe(x):
            x=str(x);return "'"+x if x[:1] in ('=','+','-','@','\t','\r') else x
        for b in qs:writer.writerow([safe(b.product.sku),safe(b.location),safe(b.batch or ''),b.condition,b.quantity,b.reserved,b.available,b.value])
        return response
    expiry=qs.filter(batch__expires_on__isnull=False,batch__expires_on__lte=timezone.localdate()+__import__('datetime').timedelta(days=30)).order_by('batch__expires_on')
    totals=qs.aggregate(value=Sum('value'))
    stats=docs.filter(status='POSTED').values('kind').annotate(count=Count('id')).order_by('kind')
    purchases=[];sales=[];production=[]
    from purchase_orders.models import PurchaseOrderItem
    from invoices.models import InvoiceItem
    for item in PurchaseOrderItem.objects.filter(purchase_order__company=company,product__company=company,purchase_order__status__in=['ISSUED','ACKNOWLEDGED']).select_related('purchase_order','product')[:100]:
        receipts=posted(company,po_item=item,document__kind='GRN',document__in=docs)
        returns=posted(company,po_item=item,document__kind='SUPPLIER_RETURN',document__in=docs)
        purchases.append((item,total(receipts),total(receipts,'damaged'),total(receipts,'rejected'),total(returns)))
    for item in InvoiceItem.objects.filter(invoice__company=company,product__company=company,invoice__status='ISSUED').select_related('invoice','product')[:100]:
        lines=posted(company,invoice_item=item,document__in=docs)
        dispatch=total(lines.filter(document__kind='DISPATCH'));returns=total(lines.filter(document__kind='SALES_RETURN'));reserved=total(lines.filter(document__kind='RESERVE'))-total(lines.filter(document__kind__in=['RELEASE','DISPATCH']))
        sales.append((item,reserved,dispatch,returns))
    if active_manufacturing(company):
        for order in ProductionOrder.objects.filter(company=company,storage__in=locations,wip__in=locations).select_related('bom__product')[:100]:
            production.append((order,total(posted(company,production=order,document__kind='OUTPUT'))))
    return render(request,'inventory/operation_reports.html',dict(value=totals['value'] or 0,transit=transit,expiry=expiry,stats=stats,purchases=purchases,sales=sales,production=production))

@inventory_required()
@require_GET
def scan_line(request):
    code=request.GET.get('code','').strip()[:200]
    company=request.active_company
    product=None;batch=None
    parts=code.split(':')
    if len(parts)==3 and parts[1]==str(company.pk) and parts[2].isascii() and parts[2].isdigit() and len(parts[2])<19:
        if parts[0]=='INV': product=Product.objects.filter(company=company,pk=int(parts[2]),is_active=True).first()
        elif parts[0]=='BAT':
            batch=ProductBatch.objects.filter(company=company,pk=int(parts[2]),product__is_active=True).select_related('product').first()
            if batch:product=batch.product
    elif code and not code.startswith(('INV:','BAT:')):
        matches=list(Product.objects.filter(company=company,is_active=True).filter(Q(sku__iexact=code)|Q(product_code__iexact=code))[:2])
        if len(matches)==1:product=matches[0]
    if not product:return JsonResponse({'error':'No unique active-company match.'},status=404)
    response=JsonResponse({'product':product.pk,'batch':batch.pk if batch else None});response['Cache-Control']='private, no-store';return response

@inventory_required(ADMIN)
@require_POST
def master_status(request,kind,pk):
    if kind not in ('warehouses','locations'):raise Http404()
    model=MASTER[kind][0]
    try:
        with catalogue_write(request,roles=(ADMIN,)) as company:
            obj=get_object_or_404(model,company=company,pk=pk)
            activate=not obj.is_active
            locations=WarehouseLocation.objects.filter(company=company,warehouse=obj) if kind=='warehouses' else WarehouseLocation.objects.filter(company=company,pk=pk)
            if not activate:
                if StockBalance.objects.filter(company=company,location__in=locations,quantity__gt=0).exists() or StockLine.objects.filter(company=company,document__status__in=['DRAFT','APPROVED']).filter(Q(location__in=locations)|Q(destination__in=locations)).exists() or ProductionOrder.objects.filter(company=company,status__in=['DRAFT','APPROVED']).filter(Q(storage__in=locations)|Q(wip__in=locations)).exists():raise ValidationError('Resolve stock and pending transactions before deactivating this warehouse or location.')
                for line in posted(company,document__kind='TRANSFER_SEND').filter(Q(location__in=locations)|Q(destination__in=locations)):
                    if total(posted(company,source=line,document__kind__in=['TRANSFER_RECEIVE','TRANSFER_RETURN']))<line.quantity:raise ValidationError('Resolve in-transit stock before deactivation.')
            elif kind=='locations' and not obj.warehouse.is_active:raise ValidationError('Reactivate the warehouse first.')
            obj.is_active=activate;obj.save(update_fields=['is_active','updated_at']);audit(request,obj,'INVENTORY_MASTER_STATUS','Warehouse/location activation changed.')
    except (ValidationError,IntegrityError) as exc:error(request,exc)
    return redirect('inventory_operation_master',kind=kind)
