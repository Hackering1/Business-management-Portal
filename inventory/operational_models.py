"""Operational inventory models. All stock writes must use operations.post_document."""
from django.db import models
from django.db.models import Q, F
from companies.models import CompanyOwnedModel

class Warehouse(CompanyOwnedModel):
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=120)
    address = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['code']
        constraints = [
            models.UniqueConstraint(fields=['company', 'id'], name='inv_wh_tenant_uq'),
            models.UniqueConstraint(fields=['company', 'code'], name='inv_wh_code_uq'),
        ]

    def __str__(self): return f"{self.code} - {self.name}"


class WarehouseLocation(CompanyOwnedModel):
    warehouse = models.ForeignKey('inventory.warehouse', on_delete=models.PROTECT)
    code = models.CharField(max_length=64)
    rack = models.CharField(max_length=40, blank=True)
    shelf = models.CharField(max_length=40, blank=True)
    bin = models.CharField(max_length=40, blank=True)
    kind = models.CharField(max_length=12, choices=[('STORAGE', 'Storage'), ('WIP', 'Work in progress')], default='STORAGE')
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['warehouse', 'code']
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=['STORAGE','WIP']), name='inv_loc_kind'),
            models.UniqueConstraint(fields=['company', 'id'], name='inv_loc_tenant_uq'),
            models.UniqueConstraint(fields=['warehouse', 'code'], name='inv_loc_code_uq'),
        ]

    def __str__(self): return f"{self.warehouse.code}/{self.code}"


class WarehouseAccess(CompanyOwnedModel):
    warehouse = models.ForeignKey('inventory.warehouse', on_delete=models.PROTECT)
    membership = models.ForeignKey('companies.membership', on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['warehouse', 'membership'], name='inv_wh_member_uq'),
        ]

    def __str__(self): return f"{self.warehouse} / {self.membership}"


class ProductBatch(CompanyOwnedModel):
    product = models.ForeignKey('inventory.product', on_delete=models.PROTECT)
    number = models.CharField(max_length=64)
    supplier_reference = models.CharField(max_length=100, blank=True)
    manufactured_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['expires_on', 'number']
        constraints = [
            models.CheckConstraint(condition=Q(manufactured_on__isnull=True) | Q(expires_on__isnull=True) | Q(expires_on__gte=F('manufactured_on')), name='inv_batch_dates'),
            models.UniqueConstraint(fields=['company', 'id'], name='inv_batch_tenant_uq'),
            models.UniqueConstraint(fields=['product', 'number'], name='inv_batch_number_uq'),
            models.UniqueConstraint(fields=['company', 'product', 'id'], name='inv_batch_product_tenant_uq'),
        ]

    def __str__(self): return f"{self.product.sku}/{self.number}"


class ProductUnit(CompanyOwnedModel):
    product = models.ForeignKey('inventory.product', on_delete=models.PROTECT)
    unit = models.ForeignKey('inventory.unitofmeasure', on_delete=models.PROTECT)
    factor = models.DecimalField(max_digits=24, decimal_places=6)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(factor__gt=0), name='inv_unit_factor_pos'),
            models.UniqueConstraint(fields=['product', 'unit'], name='inv_product_alt_unit_uq'),
        ]

    def __str__(self): return f"{self.product.sku} / {self.unit.code}"


class StockBalance(CompanyOwnedModel):
    product = models.ForeignKey('inventory.product', on_delete=models.PROTECT)
    location = models.ForeignKey('inventory.warehouselocation', on_delete=models.PROTECT)
    batch = models.ForeignKey('inventory.productbatch', on_delete=models.PROTECT, null=True, blank=True)
    condition = models.CharField(max_length=12, choices=[('USABLE', 'Usable'), ('DAMAGED', 'Damaged'), ('EXPIRED', 'Expired'), ('QUARANTINE', 'Quarantine')], default='USABLE')
    quantity = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    reserved = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    value = models.DecimalField(max_digits=24, decimal_places=6, default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=0, reserved__gte=0, value__gte=0) & Q(reserved__lte=F("quantity")), name='inv_balance_nonnegative'),
            models.CheckConstraint(condition=Q(condition__in=['USABLE','DAMAGED','EXPIRED','QUARANTINE']), name='inv_balance_condition'),
            models.CheckConstraint(condition=Q(condition='USABLE') | Q(reserved=0), name='inv_balance_usable_reserved'),
            models.CheckConstraint(condition=Q(quantity__gt=0) | Q(value=0), name='inv_balance_zero_value'),
            models.UniqueConstraint(fields=['company', 'id'], name='inv_balance_tenant_uq'),
            models.UniqueConstraint(fields=['company', 'product', 'location', 'batch', 'condition'], name='inv_balance_batch_uq', condition=Q(batch__isnull=False)),
            models.UniqueConstraint(fields=['company', 'product', 'location', 'condition'], name='inv_balance_unbatch_uq', condition=Q(batch__isnull=True)),
        ]

    @property
    def available(self):
        from django.utils import timezone
        return self.quantity - self.reserved if self.condition == "USABLE" and (not self.batch_id or not self.batch.expires_on or self.batch.expires_on >= timezone.localdate()) and self.location.kind == "STORAGE" else 0

    def __str__(self): return f"{self.product.sku} / {self.location} / {self.condition}"


class BillOfMaterial(CompanyOwnedModel):
    product = models.ForeignKey('inventory.product', on_delete=models.PROTECT)
    version = models.CharField(max_length=32)
    output_quantity = models.DecimalField(max_digits=18, decimal_places=3, default=1)
    is_approved = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(output_quantity__gt=0), name='inv_bom_qty_pos'),
            models.UniqueConstraint(fields=['company', 'id'], name='inv_bom_tenant_uq'),
            models.UniqueConstraint(fields=['product', 'version'], name='inv_bom_version_uq'),
        ]

    def __str__(self): return f"{self.product.sku} / {self.version}"


class BillOfMaterialItem(CompanyOwnedModel):
    bom = models.ForeignKey('inventory.billofmaterial', on_delete=models.PROTECT, related_name='components')
    product = models.ForeignKey('inventory.product', on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=3)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name='inv_bom_item_qty_pos'),
            models.UniqueConstraint(fields=['bom', 'product'], name='inv_bom_product_uq'),
        ]

    def __str__(self): return f"{self.bom} / {self.product.sku}"


class ProductionOrder(CompanyOwnedModel):
    bom = models.ForeignKey('inventory.billofmaterial', on_delete=models.PROTECT)
    reference = models.CharField(max_length=64)
    quantity = models.DecimalField(max_digits=18, decimal_places=3)
    storage = models.ForeignKey('inventory.warehouselocation', on_delete=models.PROTECT, related_name='production_storage')
    wip = models.ForeignKey('inventory.warehouselocation', on_delete=models.PROTECT, related_name='production_wip')
    status = models.CharField(max_length=12, choices=[('DRAFT', 'Draft'), ('APPROVED', 'Approved'), ('COMPLETE', 'Complete'), ('CANCELLED', 'Cancelled')], default='DRAFT')

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name='inv_production_qty_pos'),
            models.UniqueConstraint(fields=['company', 'id'], name='inv_production_tenant_uq'),
            models.UniqueConstraint(fields=['company', 'reference'], name='inv_production_ref_uq'),
        ]

    def __str__(self): return self.reference


class StockDocument(CompanyOwnedModel):
    reference = models.CharField(max_length=64,blank=True)
    kind = models.CharField(max_length=24, choices=[('OPENING', 'Opening stock'), ('ADJUST_IN', 'Positive adjustment'), ('ADJUST_OUT', 'Negative adjustment'), ('GRN', 'Goods receipt'), ('SUPPLIER_RETURN', 'Supplier return'), ('RESERVE', 'Sales reservation'), ('RELEASE', 'Release reservation'), ('DISPATCH', 'Sales dispatch'), ('SALES_RETURN', 'Sales return'), ('TRANSFER_SEND', 'Transfer dispatch'), ('TRANSFER_RECEIVE', 'Transfer receipt'), ('TRANSFER_RETURN', 'Transfer return to source'), ('CONDITION', 'Change stock condition'), ('PROD_RESERVE', 'Production reservation'), ('PROD_RELEASE', 'Release production reservation'), ('MATERIAL_ISSUE', 'Production material issue'), ('MATERIAL_RETURN', 'Unused material return'), ('CONSUME', 'Production consumption'), ('WASTE', 'Production wastage'), ('OUTPUT', 'Production output'), ('REVERSE', 'Reverse adjustment')])
    status = models.CharField(max_length=12, choices=[('DRAFT', 'Draft'), ('APPROVED', 'Approved'), ('POSTED', 'Posted'), ('CANCELLED', 'Cancelled')], default='DRAFT')
    reason = models.TextField(blank=True)
    created_by = models.ForeignKey('accounts.user', on_delete=models.PROTECT, related_name='inventory_created_documents')
    approved_by = models.ForeignKey('accounts.user', on_delete=models.PROTECT, related_name='inventory_approved_documents', null=True, blank=True)
    posted_by = models.ForeignKey('accounts.user', on_delete=models.PROTECT, related_name='inventory_posted_documents', null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=['OPENING', 'ADJUST_IN', 'ADJUST_OUT', 'GRN', 'SUPPLIER_RETURN', 'RESERVE', 'RELEASE', 'DISPATCH', 'SALES_RETURN', 'TRANSFER_SEND', 'TRANSFER_RECEIVE', 'TRANSFER_RETURN', 'CONDITION', 'PROD_RESERVE', 'PROD_RELEASE', 'MATERIAL_ISSUE', 'MATERIAL_RETURN', 'CONSUME', 'WASTE', 'OUTPUT', 'REVERSE']), name='inv_doc_kind'),
            models.CheckConstraint(condition=Q(status__in=['DRAFT','APPROVED','POSTED','CANCELLED']), name='inv_doc_status'),
            models.CheckConstraint(condition=~Q(status='POSTED') | Q(posted_by__isnull=False, posted_at__isnull=False, approved_by__isnull=False), name='inv_doc_posted_actor'),
            models.UniqueConstraint(fields=['company', 'id'], name='inv_doc_tenant_uq'),
            models.UniqueConstraint(fields=['company', 'reference'], name='inv_doc_ref_uq'),
        ]

    def __str__(self): return self.reference


class StockLine(CompanyOwnedModel):
    document = models.ForeignKey('inventory.stockdocument', on_delete=models.PROTECT, related_name='lines')
    product = models.ForeignKey('inventory.product', on_delete=models.PROTECT)
    location = models.ForeignKey('inventory.warehouselocation', on_delete=models.PROTECT, related_name='stock_lines')
    destination = models.ForeignKey('inventory.warehouselocation', on_delete=models.PROTECT, related_name='incoming_lines', null=True, blank=True)
    batch = models.ForeignKey('inventory.productbatch', on_delete=models.PROTECT, null=True, blank=True)
    condition = models.CharField(max_length=12, choices=[('USABLE', 'Usable'), ('DAMAGED', 'Damaged'), ('EXPIRED', 'Expired'), ('QUARANTINE', 'Quarantine')], default='USABLE')
    destination_condition = models.CharField(max_length=12, choices=[('USABLE', 'Usable'), ('DAMAGED', 'Damaged'), ('EXPIRED', 'Expired'), ('QUARANTINE', 'Quarantine')], default='USABLE')
    entry_unit = models.ForeignKey('inventory.unitofmeasure',on_delete=models.PROTECT,null=True,blank=True)
    entry_quantity = models.DecimalField(max_digits=18,decimal_places=3,default=0)
    conversion_factor = models.DecimalField(max_digits=24,decimal_places=6,default=1)
    quantity = models.DecimalField(max_digits=18, decimal_places=3)
    rejected = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    damaged = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    unit_cost = models.DecimalField(max_digits=24, decimal_places=6, default=0)
    po_item = models.ForeignKey('purchase_orders.purchaseorderitem', on_delete=models.PROTECT, null=True, blank=True)
    invoice_item = models.ForeignKey('invoices.invoiceitem', on_delete=models.PROTECT, null=True, blank=True)
    source = models.ForeignKey('inventory.stockline', on_delete=models.PROTECT, related_name='followups', null=True, blank=True)
    production = models.ForeignKey('inventory.productionorder', on_delete=models.PROTECT, null=True, blank=True)
    posted_value = models.DecimalField(max_digits=24, decimal_places=6, default=0)
    sku_snapshot = models.CharField(max_length=64, blank=True)
    unit_snapshot = models.CharField(max_length=24, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=0,rejected__gte=0,damaged__gte=0,unit_cost__gte=0,posted_value__gte=0) & (Q(quantity__gt=0) | Q(rejected__gt=0) | Q(damaged__gt=0)), name='inv_line_qty_pos'),
            models.CheckConstraint(condition=Q(condition__in=['USABLE','DAMAGED','EXPIRED','QUARANTINE'],destination_condition__in=['USABLE','DAMAGED','EXPIRED','QUARANTINE']), name='inv_line_conditions'), models.CheckConstraint(condition=Q(entry_quantity__gte=0,conversion_factor__gt=0),name='inv_line_conversion_pos'),
            models.UniqueConstraint(fields=['company', 'id'], name='inv_line_tenant_uq'),
        ]

    def __str__(self): return f"{self.document.reference} / {self.product.sku} / {self.quantity}"


class StockMovement(CompanyOwnedModel):
    line = models.ForeignKey('inventory.stockline', on_delete=models.PROTECT, related_name='movements')
    balance = models.ForeignKey('inventory.stockbalance', on_delete=models.PROTECT)
    quantity_delta = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    reserved_delta = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    value_delta = models.DecimalField(max_digits=24, decimal_places=6, default=0)
    quantity_after = models.DecimalField(max_digits=18, decimal_places=3)
    reserved_after = models.DecimalField(max_digits=18, decimal_places=3)
    value_after = models.DecimalField(max_digits=24, decimal_places=6)

    class Meta:
        ordering = ['-id']
        constraints = [
            models.CheckConstraint(condition=Q(quantity_after__gte=0,reserved_after__gte=0,value_after__gte=0,reserved_after__lte=F("quantity_after")), name='inv_move_after_nonneg'),
        ]

    def __str__(self): return f"{self.line.document.reference} / {self.quantity_delta}"
