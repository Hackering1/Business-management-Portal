from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Upper, Trim

from companies.models import Company, CompanyOwnedModel
from .constants import ProductType
from .validators import product_image_path, validate_code, validate_hsn


class InventorySettings(CompanyOwnedModel):
    company = models.OneToOneField(Company, on_delete=models.PROTECT, related_name='inventory_settings')
    is_enabled = models.BooleanField(default=False)
    manufacturing_enabled = models.BooleanField(default=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(manufacturing_enabled=False) | Q(is_enabled=True), name='inv_manufacturing_requires_inventory')]

    def __str__(self):
        return f'Inventory settings ({self.company_id})'


class ProductCategory(CompanyOwnedModel):
    parent = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='children')
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=32, validators=[validate_code])
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['company', 'code'], name='inv_cat_code_uq'),
            models.UniqueConstraint(fields=['company', 'id'], name='inv_cat_tenant_id_uq'),
            models.CheckConstraint(condition=Q(code=Upper(Trim('code'))) & ~Q(code=''), name='inv_cat_code_norm'),
            models.CheckConstraint(condition=~Q(parent=F('id')), name='inv_cat_not_self'),
        ]

    def clean(self):
        super().clean()
        seen = {self.pk} if self.pk else set()
        parent = self.parent_id
        while parent is not None:
            if parent in seen:
                raise ValidationError({'parent': 'Category hierarchy cannot contain a cycle.'})
            seen.add(parent)
            row = ProductCategory.objects.filter(pk=parent, company_id=self.company_id).values('parent_id', 'is_active').first()
            if row is None:
                raise ValidationError({'parent': 'Select a category in this company.'})
            if not row['is_active'] and self.is_active:
                raise ValidationError({'parent': 'An active category requires active ancestors.'})
            parent = row['parent_id']

    def __str__(self):
        return f'{self.name} ({self.code})'


class UnitOfMeasure(CompanyOwnedModel):
    name = models.CharField(max_length=80)
    code = models.CharField(max_length=24, validators=[validate_code])
    allow_fractional = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['company', 'code'], name='inv_unit_code_uq'),
            models.UniqueConstraint(fields=['company', 'id'], name='inv_unit_tenant_id_uq'),
            models.CheckConstraint(condition=Q(code=Upper(Trim('code'))) & ~Q(code=''), name='inv_unit_code_norm'),
        ]

    def __str__(self):
        return f'{self.name} ({self.code})'


class Product(CompanyOwnedModel):
    category = models.ForeignKey(ProductCategory, on_delete=models.PROTECT, related_name='products')
    base_unit = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name='products')
    name = models.CharField(max_length=200)
    sku = models.CharField(max_length=64, validators=[validate_code])
    product_code = models.CharField(max_length=64, blank=True, validators=[validate_code])
    description = models.TextField(blank=True)
    product_type = models.CharField(max_length=20, choices=ProductType.choices)
    hsn_code = models.CharField(max_length=12, blank=True, validators=[validate_hsn])
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0'), validators=[MinValueValidator(0), MaxValueValidator(100)], help_text='User-supplied GST default; zero does not certify exemption.')
    purchase_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)], help_text='Optional purchase price default (INR).')
    selling_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)], help_text='Optional selling price default (INR).')
    minimum_stock = models.DecimalField(max_digits=18, decimal_places=3, default=0, validators=[MinValueValidator(0)])
    track_batches = models.BooleanField(default=False)
    track_expiry = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['company', 'sku'], name='inv_product_sku_uq'),
            models.UniqueConstraint(fields=['company', 'product_code'], condition=~Q(product_code=''), name='inv_product_code_uq'),
            models.UniqueConstraint(fields=['company', 'id'], name='inv_product_tenant_id_uq'),
            models.CheckConstraint(condition=Q(sku=Upper(Trim('sku'))) & ~Q(sku=''), name='inv_product_sku_norm'),
            models.CheckConstraint(condition=Q(product_code=Upper(Trim('product_code'))), name='inv_product_code_norm'),
            models.CheckConstraint(condition=Q(purchase_price__isnull=True) | Q(purchase_price__gte=0), name='inv_purchase_price_nonneg'),
            models.CheckConstraint(condition=Q(selling_price__isnull=True) | Q(selling_price__gte=0), name='inv_selling_price_nonneg'),
            models.CheckConstraint(condition=Q(gst_rate__gte=0, gst_rate__lte=100), name='inv_gst_range'),
            models.CheckConstraint(condition=Q(product_type__in=ProductType.values), name='inv_product_type_valid'),
            models.CheckConstraint(condition=Q(track_expiry=False) | Q(track_batches=True), name='inv_expiry_requires_batch'),
            models.CheckConstraint(condition=Q(minimum_stock__gte=0), name='inv_min_stock_nonneg'),
        ]
        indexes = [models.Index(fields=['company', 'is_active', 'name'], name='inv_product_list_idx')]

    def clean(self):
        super().clean()
        errors = {}
        for field, model in [('category', ProductCategory), ('base_unit', UnitOfMeasure)]:
            value = getattr(self, f'{field}_id')
            row = model.objects.filter(pk=value, company_id=self.company_id).values('is_active').first()
            if value and (row is None or (self.is_active and not row['is_active'])):
                errors[field] = 'Select an active record in this company.'
        if self.track_expiry and not self.track_batches:
            errors['track_expiry'] = 'Expiry tracking requires batch tracking.'
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f'{self.name} ({self.sku})'


class ProductImage(CompanyOwnedModel):
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='images')
    image = models.ImageField(upload_to=product_image_path, max_length=200)
    alt_text = models.CharField(max_length=160, blank=True)
    is_primary = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-is_primary', 'sort_order', 'pk']
        constraints = [models.UniqueConstraint(fields=['product'], condition=Q(is_primary=True), name='inv_one_primary_image')]

    def clean(self):
        super().clean()
        if self.product_id and not Product.objects.filter(pk=self.product_id, company_id=self.company_id).exists():
            raise ValidationError({'product': 'Select a product in this company.'})

# Import operational models for Django app registration.
from .operational_models import (
    Warehouse, WarehouseLocation, WarehouseAccess, ProductBatch, ProductUnit, StockBalance, BillOfMaterial, BillOfMaterialItem, ProductionOrder, StockDocument, StockLine, StockMovement,
)
