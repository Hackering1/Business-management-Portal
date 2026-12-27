"""Transactional stock posting. All operations are company-serialized; no network or file writes here.
Cost is an operational moving average per physical stock bucket, not an accounting journal.
"""
from decimal import Decimal, ROUND_HALF_UP
from contextvars import ContextVar
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone
from django.shortcuts import get_object_or_404
from companies.models import CompanyBranch, Membership
from invoices.models import Invoice
from purchase_orders.models import PurchaseOrder
from .models import (InventorySettings, Product, ProductUnit, Warehouse, WarehouseLocation, WarehouseAccess, ProductBatch,
    StockBalance, StockDocument, StockLine, StockMovement, ProductionOrder, BillOfMaterial, BillOfMaterialItem)
from .services import catalogue_write, audit
from .permissions import ADMIN, MANAGERS

ZERO = Decimal('0')
_POSTED_IN_TRANSACTION = ContextVar('inventory_posted_lines', default=())
COST_STEP = Decimal('0.000001')
PROD_KINDS = {'PROD_RESERVE','PROD_RELEASE','MATERIAL_ISSUE','MATERIAL_RETURN','CONSUME','WASTE','OUTPUT'}
TRANSFER_FOLLOWUPS = ('TRANSFER_RECEIVE', 'TRANSFER_RETURN')
FOLLOW = {'RELEASE':'RESERVE','DISPATCH':'RESERVE','SALES_RETURN':'DISPATCH','SUPPLIER_RETURN':'GRN',
          'TRANSFER_RECEIVE':'TRANSFER_SEND','TRANSFER_RETURN':'TRANSFER_SEND','PROD_RELEASE':'PROD_RESERVE','MATERIAL_ISSUE':'PROD_RESERVE'}

def fail(msg):
    raise ValidationError(msg)

def access_warehouses(request):
    qs = Warehouse.objects.filter(company=request.active_company)
    if request.active_membership.role != ADMIN:
        qs = qs.filter(warehouseaccess__membership=request.active_membership, warehouseaccess__company=request.active_company)
    return qs

def access_locations(request):
    return WarehouseLocation.objects.filter(company=request.active_company, warehouse__in=access_warehouses(request))

def accessible_documents(request):
    # A user must have access to every warehouse touched by a multi-line operation.
    locations = access_locations(request)
    bad = StockLine.objects.filter(company=request.active_company).exclude(location__in=locations)
    bad_dest = StockLine.objects.filter(company=request.active_company,destination__isnull=False).exclude(destination__in=locations)
    return StockDocument.objects.filter(company=request.active_company).exclude(pk__in=bad.values('document_id')).exclude(pk__in=bad_dest.values('document_id'))

def scoped(request, model, **filters):
    return model.objects.filter(company=request.active_company, **filters)

def total(qs, field='quantity'):
    return qs.aggregate(x=Sum(field))['x'] or ZERO

def posted(company, **kw):
    # The caller may specify a kind or other fields; exclude incomplete lines.
    return StockLine.objects.filter(Q(document__status='POSTED') | Q(pk__in=_POSTED_IN_TRANSACTION.get()), company=company, **kw)

def money(x):
    return x.quantize(COST_STEP, rounding=ROUND_HALF_UP)

def valid_qty(product, qty):
    if qty < 0 or (not product.base_unit.allow_fractional and qty != qty.to_integral_value()):
        fail('Quantity must be nonnegative and respect the base unit precision.')

def active_manufacturing(company):
    return InventorySettings.objects.filter(company=company,is_enabled=True,manufacturing_enabled=True).exists()

def in_transit_lines(company, **filters):
    settled = Q(followups__company=company, followups__document__status='POSTED',
                followups__document__kind__in=TRANSFER_FOLLOWUPS)
    return posted(company, document__kind='TRANSFER_SEND', **filters).annotate(
        settled_quantity=Sum('followups__quantity', filter=settled, default=ZERO),
        settled_value=Sum('followups__posted_value', filter=settled, default=ZERO),
    ).filter(quantity__gt=F('settled_quantity'))

def pending_inventory(company):
    if StockDocument.objects.filter(company=company,status__in=['DRAFT','APPROVED']).exists(): return True
    if StockBalance.objects.filter(company=company,reserved__gt=0).exists(): return True
    if ProductionOrder.objects.filter(company=company,status__in=['DRAFT','APPROVED']).exists(): return True
    return in_transit_lines(company).exists()


def check_production_reconciled(company, order):
    if StockLine.objects.filter(company=company, production=order, document__status__in=['DRAFT', 'APPROVED']).exists():
        fail('Post or cancel pending production transactions first.')
    if StockBalance.objects.filter(company=company, location=order.wip, quantity__gt=0).exists():
        fail('Return or reconcile materials at the work-in-progress location first.')
    lines = posted(company, production=order)
    reserved = total(lines.filter(document__kind='PROD_RESERVE'))
    settled = total(lines.filter(document__kind__in=['PROD_RELEASE', 'MATERIAL_ISSUE']))
    if reserved != settled:
        fail('Release the remaining material reservations first.')

def validate_line(request, line, kind):
    company=request.active_company
    if line.company_id != company.pk or line.product.company_id != company.pk:
        fail('Product and line must belong to the active company.')
    for loc in (line.location, line.destination):
        if loc and not access_locations(request).filter(pk=loc.pk,is_active=True,warehouse__is_active=True).exists():
            fail('Warehouse or location access denied or inactive.')
    if not line.product.is_active: fail('Product is inactive.')
    for q in (line.quantity,line.damaged,line.rejected): valid_qty(line.product,q)
    if kind!='GRN' and (line.damaged or line.rejected or line.quantity<=0): fail('Only a goods receipt accepts damaged or rejected quantities; enter a positive quantity.')
    if kind=='GRN' and line.quantity+line.damaged+line.rejected<=0: fail('Enter received quantities.')
    if line.product.track_batches and not line.batch_id: fail('A batch is required for this product.')
    if line.batch_id and (not line.product.track_batches or line.batch.company_id!=company.pk or line.batch.product_id!=line.product_id): fail('Batch does not match the tracked product.')
    if line.product.track_expiry and not line.batch.expires_on: fail('An expiry date is required.')
    if kind in PROD_KINDS:
        if not active_manufacturing(company) or not line.production_id or line.production.company_id!=company.pk: fail('Manufacturing must be enabled and a production order selected.')
        if not access_locations(request).filter(pk=line.production.storage_id).exists() or not access_locations(request).filter(pk=line.production.wip_id).exists():fail('Access to both production locations is required.')
    elif line.production_id: fail('Production order is only allowed on manufacturing transactions.')
    if line.source_id and not accessible_documents(request).filter(pk=line.source.document_id).exists():fail('Source warehouse access denied.')
    if request.active_membership.role==Membership.Role.STAFF:
        if line.po_item_id and line.po_item.purchase_order.created_by_id!=request.user.pk:fail('Purchase order access denied.')
        if line.invoice_item_id and line.invoice_item.invoice.created_by_id!=request.user.pk:fail('Invoice access denied.')
    if kind in FOLLOW or kind=='REVERSE':
        if not line.source_id or line.source.company_id!=company.pk or line.source.document.status!='POSTED': fail('Select a posted source line in this company.')
        if line.source.product_id!=line.product_id or line.source.batch_id!=line.batch_id: fail('Source product and batch must match.')
        if kind in FOLLOW and line.source.document.kind!=FOLLOW[kind]: fail('Invalid source transaction type.')
    elif line.source_id: fail('Source line is not applicable to this transaction.')
    if kind in {'GRN','SUPPLIER_RETURN'}:
        if not line.po_item_id or line.po_item.purchase_order.company_id!=company.pk or line.po_item.product_id!=line.product_id: fail('Select a product-linked purchase order item.')
    elif line.po_item_id: fail('Purchase order item is not applicable.')
    if kind in {'RESERVE','RELEASE','DISPATCH','SALES_RETURN'}:
        if not line.invoice_item_id or line.invoice_item.invoice.company_id!=company.pk or line.invoice_item.product_id!=line.product_id: fail('Select a product-linked invoice item.')
    elif line.invoice_item_id: fail('Invoice item is not applicable.')
    if kind in {'TRANSFER_SEND','MATERIAL_ISSUE','MATERIAL_RETURN'}:
        if not line.destination_id or line.destination_id==line.location_id: fail('Select a different destination location.')
    elif line.destination_id: fail('Destination is not applicable; follow-up transfer destination is its selected location.')
    if kind not in PROD_KINDS and (line.location.kind!='STORAGE' or (line.destination_id and line.destination.kind!='STORAGE')): fail('Use a storage location for non-production transactions.')
    if kind in {'GRN','RESERVE','RELEASE','DISPATCH','PROD_RESERVE','PROD_RELEASE','MATERIAL_ISSUE','MATERIAL_RETURN','CONSUME','OUTPUT'} and line.condition!='USABLE': fail('This transaction requires the usable stock condition.')
    if kind in {'TRANSFER_SEND','TRANSFER_RECEIVE','TRANSFER_RETURN','SUPPLIER_RETURN','SALES_RETURN'} and line.source_id and kind!='SALES_RETURN' and line.condition!=line.source.condition and not (kind=='SUPPLIER_RETURN' and line.condition=='DAMAGED'): fail('Stock condition must match the source transaction.')
    if kind not in {'OPENING','ADJUST_IN','GRN','OUTPUT'} and line.unit_cost: fail('Costs are derived from posted stock or the source transaction for this operation.')

def validate_billing_warehouse(document, line, kind):
    # New stock receipts/reservations belong to the warehouse explicitly linked
    # to the billing branch. Legacy documents and branches without a link retain
    # their existing workflow. Follow-ups of existing postings use their source.
    if not document.branch_id or kind not in {'GRN', 'RESERVE'}:
        return
    branch = CompanyBranch.objects.filter(company_id=line.company_id, pk=document.branch_id).first()
    if branch is None:
        fail('Billing branch belongs to another company.')
    if branch.warehouse_id and branch.warehouse_id != line.location.warehouse_id:
        fail('Select the warehouse linked to the document billing branch.')


def lock_financial(line, kind):
    # Serialize posting against existing cancellation actions; cancellation takes the same document lock.
    if line.po_item_id:
        po=PurchaseOrder.objects.select_for_update().get(pk=line.po_item.purchase_order_id,company=line.company)
        if po.status not in ('ISSUED','ACKNOWLEDGED'): fail('Purchase order must be issued or acknowledged.')
        validate_billing_warehouse(po, line, kind)
        if line.po_item.unit != line.product.base_unit.code: fail('Financial item unit must match the product base unit.')
    if line.invoice_item_id:
        inv=Invoice.objects.select_for_update().get(pk=line.invoice_item.invoice_id,company=line.company)
        if inv.status!='ISSUED': fail('Invoice must be issued.')
        validate_billing_warehouse(inv, line, kind)
        if line.invoice_item.unit != line.product.base_unit.code: fail('Financial item unit must match the product base unit.')

def bucket(line, location=None, condition=None):
    obj, _=StockBalance.objects.select_for_update().get_or_create(company=line.company,product=line.product,
          location=location or line.location,batch=line.batch,condition=condition or line.condition)
    return obj

def movement(line, bal, q=ZERO, r=ZERO, v=ZERO):
    newq=bal.quantity+q; newr=bal.reserved+r; newv=money(bal.value+v)
    if newq<0 or newr<0 or newr>newq or newv<0 or (newq==0 and newv!=0): fail('Insufficient stock or invalid reservation/value. No stock was changed.')
    if newr and bal.condition!='USABLE': fail('Non-usable stock cannot be reserved.')
    bal.quantity=newq;bal.reserved=newr;bal.value=newv
    bal.save(update_fields=['quantity','reserved','value','updated_at'])
    StockMovement.objects.create(company=line.company,line=line,balance=bal,quantity_delta=q,reserved_delta=r,value_delta=v,quantity_after=newq,reserved_after=newr,value_after=newv)

def fresh(line):
    if line.batch_id and line.batch.expires_on and line.batch.expires_on<timezone.localdate(): fail('Expired batch cannot be reserved, dispatched or consumed.')

def fefo(line):
    fresh(line)
    if not line.product.track_expiry:return
    qs=StockBalance.objects.filter(company=line.company,product=line.product,location=line.location,condition='USABLE',batch__expires_on__gte=timezone.localdate(),batch__expires_on__lt=line.batch.expires_on)
    if any(b.quantity>b.reserved for b in qs):fail('Earlier unexpired batch has free stock at this location. Use FEFO.')

def deduct(line, bal, q, reserved=False):
    if q<=0 or q>(bal.reserved if reserved else bal.quantity-bal.reserved):fail('Insufficient reserved or free stock.')
    value=bal.value if q==bal.quantity else money(bal.value*q/bal.quantity)
    movement(line,bal,-q,-q if reserved else ZERO,-value)
    return value

def add(line, bal, q, value):
    if q:movement(line,bal,q,ZERO,money(value))

def source_remaining(line, kinds, limit=None):
    source=line.source
    used=total(posted(line.company,source=source,document__kind__in=kinds))
    if line.quantity> (source.quantity if limit is None else limit)-used:fail('Quantity exceeds the outstanding source quantity.')
    return used

def source_value(line, kinds):
    source=line.source; qs=posted(line.company,source=source,document__kind__in=kinds)
    used=total(qs); remaining=source.quantity-used
    if line.quantity>remaining or remaining<=0:fail('Quantity exceeds source quantity.')
    value=source.posted_value-total(qs,'posted_value')
    return value if line.quantity==remaining else money(value*line.quantity/remaining)

def same_reservation(line):
    s=line.source
    if s.location_id!=line.location_id or s.invoice_item_id!=line.invoice_item_id or s.production_id!=line.production_id:fail('Reservation source, location and order must match.')

def production_rules(line,kind):
    order=ProductionOrder.objects.select_for_update().get(pk=line.production_id,company=line.company)
    if order.status!='APPROVED':fail('Production order must be approved.')
    if kind=='OUTPUT':
        if line.product_id!=order.bom.product_id or line.location_id!=order.storage_id:fail('Output must be the BOM product in the production storage location.')
        if total(posted(line.company,production=order,document__kind='OUTPUT'))+line.quantity>order.quantity:fail('Production output exceeds order quantity.')
        # Require proportional component consumption (wastage is not productive consumption).
        new_output=total(posted(line.company,production=order,document__kind='OUTPUT'))+line.quantity
        for item in order.bom.components.all():
            if total(posted(line.company,production=order,document__kind='CONSUME',product=item.product))*order.bom.output_quantity < item.quantity*new_output:
                fail('Record sufficient component consumption before posting output.')
    else:
        if not order.bom.components.filter(product=line.product).exists():fail('Product is not a component of the approved BOM.')
        if kind in {'PROD_RESERVE','PROD_RELEASE','MATERIAL_ISSUE'} and line.location_id!=order.storage_id:fail('Use the production storage location.')
        if kind=='MATERIAL_ISSUE' and line.destination_id!=order.wip_id:fail('Issue material to the order WIP location.')
        if kind in {'MATERIAL_RETURN','CONSUME','WASTE'} and line.location_id!=order.wip_id:fail('Use the production WIP location.')
        if kind=='MATERIAL_RETURN' and line.destination_id!=order.storage_id:fail('Return unused material to the order storage location.')
        # WIP stock must also belong to this order; shared WIP locations are not allowed for open orders.
    return order

def apply_line(request,line,kind):
    validate_line(request,line,kind);lock_financial(line,kind)
    if kind in PROD_KINDS:production_rules(line,kind)
    q=line.quantity; company=line.company; value=ZERO
    if kind in {'OPENING','ADJUST_IN'}:
        if kind=='OPENING' and StockMovement.objects.filter(company=company,balance__product=line.product,balance__location=line.location,balance__batch=line.batch,balance__condition=line.condition).exists():fail('Opening stock must be the first movement for this stock bucket.')
        value=money(q*line.unit_cost);add(line,bucket(line),q,value)
    elif kind=='ADJUST_OUT':value=deduct(line,bucket(line),q)
    elif kind=='GRN':
        received=posted(company,po_item=line.po_item,document__kind='GRN')
        returned=posted(company,po_item=line.po_item,document__kind='SUPPLIER_RETURN')
        # Accepted and damaged quantities count toward the order; rejected replacements require a recorded reason.
        prior=total(received)+total(received,'damaged')-total(returned)
        if prior+q+line.damaged>line.po_item.quantity:fail('Accepted and damaged receipts exceed the ordered quantity.')
        if prior+total(received,'rejected')+q+line.damaged+line.rejected>line.po_item.quantity and not line.document.reason.strip():fail('Explain authorized replacement of rejected goods before posting.')
        if q:fresh(line)
        # Net PO line price after discount; recoverable GST is not added. Explicit cost override only on draft with reason.
        po_cost=money(line.po_item.unit_price*(Decimal('100')-line.po_item.discount_percent)/Decimal('100'))
        c=line.unit_cost if line.unit_cost else po_cost
        if line.unit_cost and line.unit_cost!=po_cost and not line.document.reason.strip():fail('Explain the receipt cost override.')
        value=money(q*c);add(line,bucket(line),q,value)
        if line.damaged:add(line,bucket(line,condition='DAMAGED'),line.damaged,money(line.damaged*c))
    elif kind=='SUPPLIER_RETURN':
        s=line.source
        if s.po_item_id!=line.po_item_id or s.location_id!=line.location_id:fail('Return must match receipt purchase item and location.')
        limit=s.damaged if line.condition=='DAMAGED' else s.quantity
        used=total(posted(company,source=s,document__kind='SUPPLIER_RETURN',condition=line.condition))
        if used+q>limit:fail('Supplier return exceeds original received condition quantity.')
        value=deduct(line,bucket(line),q)
    elif kind in {'RESERVE','PROD_RESERVE'}:
        fefo(line);bal=bucket(line)
        if q>bal.quantity-bal.reserved:fail('Insufficient available stock.')
        if kind=='RESERVE':
            reserved=posted(company,invoice_item=line.invoice_item,document__kind='RESERVE'); released=posted(company,invoice_item=line.invoice_item,document__kind='RELEASE')
            if total(reserved)-total(released)+q>line.invoice_item.quantity:fail('Reservation exceeds invoice quantity.')
        else:
            order=line.production; item=order.bom.components.get(product=line.product)
            required=item.quantity*order.quantity/order.bom.output_quantity
            if total(posted(company,production=order,product=line.product,document__kind='PROD_RESERVE'))-total(posted(company,production=order,product=line.product,document__kind='PROD_RELEASE'))+q>required and not line.document.reason.strip():fail('Explain any material reservation exceeding the planned BOM requirement.')
        movement(line,bal,r=q)
    elif kind in {'RELEASE','DISPATCH','PROD_RELEASE','MATERIAL_ISSUE'}:
        same_reservation(line)
        kinds=['RELEASE','DISPATCH'] if kind in {'RELEASE','DISPATCH'} else ['PROD_RELEASE','MATERIAL_ISSUE']
        source_remaining(line,kinds)
        bal=bucket(line)
        if kind in {'RELEASE','PROD_RELEASE'}:movement(line,bal,r=-q)
        else:
            fresh(line);value=deduct(line,bal,q,True)
            if kind=='MATERIAL_ISSUE':add(line,bucket(line,location=line.destination),q,value)
    elif kind=='SALES_RETURN':
        if line.source.invoice_item_id!=line.invoice_item_id:fail('Return invoice must match dispatch.')
        if line.condition=='USABLE':fresh(line)
        value=source_value(line,['SALES_RETURN']);add(line,bucket(line),q,value)
    elif kind=='TRANSFER_SEND':
        if line.condition=='USABLE':fefo(line)
        value=deduct(line,bucket(line),q)
    elif kind in {'TRANSFER_RECEIVE','TRANSFER_RETURN'}:
        s=line.source;target=s.destination_id if kind=='TRANSFER_RECEIVE' else s.location_id
        if line.location_id!=target:fail('Location must match dispatched transfer destination or original source.')
        # Receiving user must have access to both sides for this first implementation.
        if not access_locations(request).filter(pk=s.location_id).exists() or not access_locations(request).filter(pk=s.destination_id).exists():fail('Access to both transfer warehouses is required.')
        value=source_value(line,TRANSFER_FOLLOWUPS);add(line,bucket(line),q,value)
    elif kind=='CONDITION':
        if line.condition==line.destination_condition:fail('Select a different stock condition.')
        if line.destination_condition=='USABLE':fresh(line)
        value=deduct(line,bucket(line),q);add(line,bucket(line,condition=line.destination_condition),q,value)
    elif kind in {'CONSUME','WASTE','MATERIAL_RETURN'}:
        if kind=='CONSUME':fresh(line)
        value=deduct(line,bucket(line),q)
        if kind=='MATERIAL_RETURN':add(line,bucket(line,location=line.destination),q,value)
    elif kind=='OUTPUT':
        fresh(line)
        # Explicit provisional production cost; finance policy must be approved before accounting use.
        if not line.document.reason.strip():fail('Record the approved provisional production costing basis in the reason.')
        value=money(q*line.unit_cost);add(line,bucket(line),q,value)
    elif kind=='REVERSE':
        s=line.source
        if s.document.kind not in {'OPENING','ADJUST_IN','ADJUST_OUT'} or s.location_id!=line.location_id or s.condition!=line.condition:fail('Only standalone adjustments/opening stock can be reversed here.')
        source_remaining(line,['REVERSE'])
        if s.document.kind in {'OPENING','ADJUST_IN'}:value=deduct(line,bucket(line),q)
        else:value=source_value(line,['REVERSE']);add(line,bucket(line),q,value)
    else:fail('Unsupported transaction.')
    line.posted_value=value;line.sku_snapshot=line.product.sku;line.unit_snapshot=line.product.base_unit.code
    line.save(update_fields=['posted_value','sku_snapshot','unit_snapshot','updated_at'])

def create_document(request, header_form, formset):
    with catalogue_write(request,roles=(ADMIN,Membership.Role.MANAGER,Membership.Role.STAFF)) as company:
        doc=header_form.save(commit=False);doc.company=company;doc.created_by=request.user
        if not doc.reference:
            from documents.models import DocumentSequence
            from documents.services import financial_year
            code='INV_'+doc.kind
            year=financial_year()
            prefix={'GRN':'GRN','DISPATCH':'DO','TRANSFER_SEND':'ST','TRANSFER_RECEIVE':'STR','SUPPLIER_RETURN':'SR','SALES_RETURN':'SRT','OUTPUT':'PROD'}.get(doc.kind,'STK')
            # Separate per-type sequence and reference includes kind to prevent collisions across prefixes.
            seq,_=DocumentSequence.objects.get_or_create(company=company,document_type=code,financial_year=year,defaults={'prefix':prefix,'last_number':0})
            seq=DocumentSequence.objects.select_for_update().get(pk=seq.pk)
            seq.last_number+=1;seq.save(update_fields=['last_number'])
            doc.reference=f'{prefix}/{doc.kind}/{year}/{seq.last_number:06d}'
        doc.full_clean();doc.save()
        for form in formset:
            if not form.cleaned_data or form.cleaned_data.get('DELETE'):continue
            line=form.save(commit=False);line.company=company;line.document=doc
            line.entry_quantity=line.quantity
            factor=Decimal('1')
            if line.entry_unit_id and line.entry_unit_id!=line.product.base_unit_id:
                conversion=ProductUnit.objects.filter(company=company,product=line.product,unit=line.entry_unit,unit__is_active=True).first()
                if not conversion:fail('No product conversion exists for the selected unit.')
                factor=conversion.factor
            line.conversion_factor=factor
            for field in ('quantity','damaged','rejected'):
                raw=Decimal(getattr(line,field))
                if line.entry_unit_id and not line.entry_unit.allow_fractional and raw!=raw.to_integral_value():fail('Entered unit requires a whole number.')
                base=raw*factor
                if abs(base) >= Decimal('1e15'):
                    fail('Converted quantity is too large. Split it into smaller lines.')
                stock_quantity = base.quantize(Decimal('0.001'))
                if base != stock_quantity:
                    fail('Converted quantity exceeds base unit precision; use an exact quantity.')
                setattr(line, field, stock_quantity)
            line.full_clean();validate_line(request,line,doc.kind);lock_financial(line,doc.kind);line.save()
        if not doc.lines.exists():fail('At least one line is required.')
        audit(request,doc,'INVENTORY_DRAFT','Stock transaction draft created.')
        return doc

def transition_document(request, pk, action):
    with catalogue_write(request) as company:
        doc=get_object_or_404(accessible_documents(request).select_for_update(),pk=pk)
        if action=='post' and doc.status=='POSTED':return doc
        if action=='approve' and doc.status=='DRAFT':
            for line in doc.lines.all():validate_line(request,line,doc.kind)
            doc.status='APPROVED';doc.approved_by=request.user
        elif action=='cancel' and doc.status in {'DRAFT','APPROVED'}:doc.status='CANCELLED'
        elif action=='post' and doc.status=='APPROVED':
            lines=list(doc.lines.select_related('product__base_unit','location__warehouse','destination__warehouse','batch','source__document','production','po_item__purchase_order','invoice_item__invoice').order_by('pk'))
            if not lines:fail('No lines to post.')
            token=_POSTED_IN_TRANSACTION.set(())
            try:
                for line in lines:
                    apply_line(request,line,doc.kind)
                    _POSTED_IN_TRANSACTION.set((*_POSTED_IN_TRANSACTION.get(),line.pk))
            finally:
                _POSTED_IN_TRANSACTION.reset(token)
            doc.status='POSTED';doc.posted_by=request.user;doc.posted_at=timezone.now()
        else:fail('Invalid stock document transition.')
        doc.save(update_fields=['status','approved_by','posted_by','posted_at','updated_at'])
        audit(request,doc,'INVENTORY_'+action.upper(),f'{doc.reference}: {doc.status}.')
        return doc

# Lock-aware cancellation guards, called even when Inventory is disabled.
def invoice_has_stock_history(invoice):
    qs=StockLine.objects.filter(company=invoice.company,invoice_item__invoice=invoice)
    if qs.filter(document__status__in=['DRAFT','APPROVED']).exists() or qs.filter(document__status='POSTED',document__kind='DISPATCH').exists():return True
    p=qs.filter(document__status='POSTED')
    return total(p.filter(document__kind='RESERVE')) != total(p.filter(document__kind='RELEASE'))

def purchase_has_stock_history(po):
    return StockLine.objects.filter(company=po.company,po_item__purchase_order=po,document__status__in=['DRAFT','APPROVED','POSTED']).exists()
