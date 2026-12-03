from django import forms
from django.forms import modelformset_factory
from django.db.models import Q
from companies.models import Membership
from purchase_orders.models import PurchaseOrderItem
from invoices.models import InvoiceItem
from .forms import CompanyForm
from .models import (Warehouse, WarehouseLocation, WarehouseAccess, ProductBatch, ProductUnit, Product,
    StockDocument, StockLine, BillOfMaterial, BillOfMaterialItem, ProductionOrder, UnitOfMeasure)
from .operations import access_warehouses, access_locations, accessible_documents, active_manufacturing
from .permissions import ADMIN

class OperationForm(CompanyForm):
    def __init__(self,*args,request,**kwargs):
        self.request=request
        super().__init__(*args,company=request.active_company,**kwargs)
        for name,field in self.fields.items():
            if isinstance(field,forms.ModelChoiceField):
                model=field.queryset.model
                if model==Warehouse: qs=access_warehouses(request)
                elif model==WarehouseLocation: qs=access_locations(request)
                elif model==StockLine: qs=StockLine.objects.filter(company=self.company,document__in=accessible_documents(request),document__status='POSTED')
                elif model==PurchaseOrderItem:
                    qs=model.objects.filter(purchase_order__company=self.company,purchase_order__status__in=['ISSUED','ACKNOWLEDGED'],product__company=self.company)
                    if request.active_membership.role==Membership.Role.STAFF:qs=qs.filter(purchase_order__created_by=request.user)
                elif model==InvoiceItem:
                    qs=model.objects.filter(invoice__company=self.company,invoice__status='ISSUED',product__company=self.company)
                    if request.active_membership.role==Membership.Role.STAFF:qs=qs.filter(invoice__created_by=request.user)
                elif model==ProductionOrder: qs=model.objects.filter(company=self.company,storage__in=access_locations(request),wip__in=access_locations(request))
                else: qs=model.objects.filter(company=self.company)
                field.queryset=qs
                if model in (PurchaseOrderItem,InvoiceItem):field.label_from_instance=lambda obj: f'{getattr(obj,"purchase_order",None) or obj.invoice} / {obj.description} / {obj.quantity}'
        if 'kind' in self.fields and isinstance(self.instance,StockDocument):
            if not active_manufacturing(self.company):
                from .operations import PROD_KINDS
                self.fields['kind'].choices=[(k,v) for k,v in self.fields['kind'].choices if k not in PROD_KINDS]
            if request.active_membership.role==Membership.Role.STAFF:
                # Staff may create operational drafts, not enter confidential costs or financial references outside own documents.
                self.fields['kind'].choices=[(k,v) for k,v in self.fields['kind'].choices if k not in {'OPENING','ADJUST_IN','OUTPUT'}]

class WarehouseForm(OperationForm):
    class Meta:
        model=Warehouse; fields=['code','name','address']
class LocationForm(OperationForm):
    class Meta:
        model=WarehouseLocation; fields=['warehouse','code','rack','shelf','bin','kind']
class AccessForm(OperationForm):
    class Meta:
        model=WarehouseAccess; fields=['warehouse','membership']
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['membership'].queryset=self.fields['membership'].queryset.filter(is_active=True)
class BatchForm(OperationForm):
    class Meta:
        model=ProductBatch; fields=['product','number','supplier_reference','manufactured_on','expires_on']
        widgets={k:forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d') for k in ['manufactured_on','expires_on']}
    def clean(self):
        data=super().clean();product=data.get('product')
        if product and not product.track_batches:self.add_error('product','Product must have batch tracking enabled.')
        if product and product.track_expiry and not data.get('expires_on'):self.add_error('expires_on','Expiry date required.')
        return data
class ConversionForm(OperationForm):
    class Meta:
        model=ProductUnit; fields=['product','unit','factor']
    def clean(self):
        data=super().clean(); p=data.get('product');u=data.get('unit')
        if p and u and p.base_unit_id==u.pk:self.add_error('unit','The base unit does not need conversion.')
        return data
class HeaderForm(OperationForm):
    reference=forms.CharField(max_length=64,required=False,help_text='Leave blank for automatic inventory-only numbering.',widget=forms.TextInput(attrs={'class':'form-control'}))
    class Meta:
        model=StockDocument; fields=['reference','kind','reason'];widgets={'reason':forms.Textarea(attrs={'rows':2})}
class LineForm(OperationForm):
    class Meta:
        model=StockLine; fields=['product','location','destination','batch','condition','destination_condition','entry_unit','quantity','rejected','damaged','unit_cost','po_item','invoice_item','source','production']
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['entry_unit'].help_text='Leave blank for base units. Otherwise enter quantities in the selected configured alternative unit. Unit cost is always per base unit.'
        for f in ('rejected','damaged','unit_cost'):
            self.fields[f].required=False
        if self.request.active_membership.role==Membership.Role.STAFF:self.fields.pop('unit_cost')
    def clean(self):
        data=super().clean()
        for f in ('rejected','damaged','unit_cost'):
            if f in self.fields and data.get(f) is None:data[f]=0
        return data
LineFormSet=modelformset_factory(StockLine,form=LineForm,extra=1,min_num=1,validate_min=True,max_num=30,validate_max=True,absolute_max=40,can_delete=True)
class BOMForm(OperationForm):
    class Meta:
        model=BillOfMaterial;fields=['product','version','output_quantity']
class ComponentForm(OperationForm):
    class Meta:
        model=BillOfMaterialItem;fields=['product','quantity']
ComponentFormSet=modelformset_factory(BillOfMaterialItem,form=ComponentForm,extra=1,min_num=1,validate_min=True,max_num=40,validate_max=True,absolute_max=50,can_delete=True)
class ProductionForm(OperationForm):
    class Meta:
        model=ProductionOrder;fields=['reference','bom','quantity','storage','wip']
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self.fields['bom'].queryset=self.fields['bom'].queryset.filter(is_approved=True)
