"""Catalogue mutations; never modify existing financial documents or stock."""
import logging
from contextlib import contextmanager

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404

from companies.models import Company, Membership
from documents.services import record_audit
from .constants import MAX_IMAGES
from .models import InventorySettings, Product, ProductCategory, ProductImage, UnitOfMeasure
from .permissions import ADMIN, MANAGERS, enabled

logger = logging.getLogger(__name__)


@contextmanager
def catalogue_write(request, *, roles=MANAGERS, activation=True):
    """Serialize with company deletion, team changes and other catalogue writes."""
    with transaction.atomic():
        company = Company.objects.select_for_update(no_key=True).filter(pk=request.active_company.pk, status=Company.Status.ACTIVE).first()
        if company is None or not Membership.objects.filter(
            pk=request.active_membership.pk, company=company, user=request.user,
            user__is_active=True, user__is_platform_admin=False, is_active=True, role__in=roles,
        ).exists():
            raise PermissionDenied('Workspace permission changed.')
        if activation and not enabled(company):
            raise PermissionDenied('Inventory is disabled.')
        yield company


def audit(request, obj, event, description):
    record_audit(company=request.active_company, actor=request.user, obj=obj,
                 event=event, description=description, request=request)


def set_activation(request, is_enabled, manufacturing_enabled=False):
    from .operations import pending_inventory
    from .models import ProductionOrder, StockBalance
    if manufacturing_enabled and not is_enabled:
        raise ValidationError("Manufacturing requires Inventory.")
    with catalogue_write(request, roles=(ADMIN,), activation=False) as company:
        obj, created = InventorySettings.objects.get_or_create(company=company)
        if obj.is_enabled and not is_enabled and pending_inventory(company):
            raise ValidationError('Resolve draft transactions, reservations, transfers and production orders before disabling Inventory.')
        if obj.manufacturing_enabled and not manufacturing_enabled and (ProductionOrder.objects.filter(company=company,status__in=['DRAFT','APPROVED']).exists() or StockBalance.objects.filter(company=company,location__kind='WIP',quantity__gt=0).exists()):
            raise ValidationError('Resolve open production orders and WIP before disabling manufacturing.')
        if created or obj.is_enabled != is_enabled or obj.manufacturing_enabled != manufacturing_enabled:
            obj.is_enabled = is_enabled
            obj.manufacturing_enabled = manufacturing_enabled
            obj.save(update_fields=['is_enabled', 'manufacturing_enabled', 'updated_at'])
            audit(request, obj, 'INVENTORY_ACTIVATION', 'Inventory enabled.' if is_enabled else 'Inventory disabled; catalogue retained.')
        return obj


def save_catalogue(request, form):
    # Caller validates form and loads the instance inside catalogue_write.
    obj = form.save(commit=False)
    obj.company = request.active_company
    created = obj.pk is None
    if isinstance(obj, Product) and obj.pk:
        from .models import StockLine, ProductBatch, ProductUnit, BillOfMaterial, BillOfMaterialItem
        from invoices.models import InvoiceItem
        from quotations.models import QuotationItem
        from purchase_orders.models import PurchaseOrderItem
        old = Product.objects.get(pk=obj.pk, company=obj.company)
        if any(getattr(old, key) != getattr(obj, key) for key in ("base_unit_id", "track_batches", "track_expiry", "product_type", "sku")) and any(model.objects.filter(product_id=obj.pk).exists() for model in (StockLine, ProductBatch, ProductUnit, BillOfMaterial, BillOfMaterialItem, InvoiceItem, QuotationItem, PurchaseOrderItem)):
            raise ValidationError("Product identity, base unit, tracking and classification cannot change after operational or document references exist.")
    if isinstance(obj, UnitOfMeasure) and obj.pk and obj.products.exists():
        old = UnitOfMeasure.objects.get(pk=obj.pk, company=obj.company)
        if old.code != obj.code or old.allow_fractional != obj.allow_fractional:
            raise ValidationError("A unit code or precision cannot change while products reference it.")
    obj.full_clean()
    obj.save()
    audit(request, obj, 'INVENTORY_CREATE' if created else 'INVENTORY_UPDATE', f'{obj._meta.verbose_name.capitalize()} {obj.pk} saved.')
    return obj


def set_active(request, model, pk, active):
    with catalogue_write(request) as company:
        obj = get_object_or_404(model.objects.filter(company=company), pk=pk)
        if obj.is_active == active:
            return obj
        if not active:
            if isinstance(obj, Product):
                from .models import StockBalance, StockLine, BillOfMaterial, BillOfMaterialItem
                from .operations import in_transit_lines
                if StockBalance.objects.filter(company=company, product=obj, quantity__gt=0).exists():
                    raise ValidationError('Clear the remaining stock before deactivating this product.')
                if StockLine.objects.filter(company=company, product=obj, document__status__in=['DRAFT', 'APPROVED']).exists():
                    raise ValidationError('Post or cancel pending stock transactions for this product first.')
                if in_transit_lines(company, product=obj).exists():
                    raise ValidationError('Receive or return the remaining in-transit stock before deactivating this product.')
                if (BillOfMaterial.objects.filter(company=company, product=obj, is_approved=True).exists()
                        or BillOfMaterialItem.objects.filter(company=company, product=obj, bom__is_approved=True).exists()):
                    raise ValidationError('An approved bill of materials uses this product. Keep it active for manufacturing.')
            if isinstance(obj, ProductCategory) and (obj.children.filter(is_active=True).exists() or obj.products.filter(is_active=True).exists()):
                raise ValidationError('Deactivate or move active child categories and products first.')
            if isinstance(obj, UnitOfMeasure) and obj.products.filter(is_active=True).exists():
                raise ValidationError('Deactivate or reassign active products using this unit first.')
        obj.is_active = active
        obj.full_clean()
        obj.save(update_fields=['is_active', 'updated_at'])
        audit(request, obj, 'INVENTORY_REACTIVATE' if active else 'INVENTORY_DEACTIVATE', f'{obj._meta.verbose_name.capitalize()} {obj.pk} status changed.')
        return obj


def cleanup_file(storage, name):
    try:
        storage.delete(name)
    except Exception:
        logger.exception('Inventory file cleanup failed; review private media storage.')


def add_image(request, product_pk, form):
    obj = None
    try:
        with catalogue_write(request) as company:
            product = get_object_or_404(Product.objects.filter(company=company), pk=product_pk)
            images = ProductImage.objects.filter(company=company, product=product)
            if images.count() >= MAX_IMAGES:
                raise ValidationError('A product may have at most five images.')
            obj = form.save(commit=False)
            obj.company = company
            obj.product = product
            if not images.exists():
                obj.is_primary = True
            if obj.is_primary:
                images.filter(is_primary=True).update(is_primary=False)
            obj.full_clean()
            obj.save()
            audit(request, obj, 'INVENTORY_IMAGE_ADD', f'Image added to product {product.pk}.')
            return obj
    except Exception:
        # The transaction above owns the upload; remove its newly written file if it fails.
        if obj is not None and obj.image and obj.image._committed:
            cleanup_file(obj.image.storage, obj.image.name)
        raise


def remove_image(request, pk):
    with catalogue_write(request) as company:
        obj = get_object_or_404(ProductImage.objects.filter(company=company), pk=pk)
        product_pk = obj.product_id
        storage, name = obj.image.storage, obj.image.name
        primary = obj.is_primary
        audit(request, obj, 'INVENTORY_IMAGE_REMOVE', f'Image removed from product {product_pk}.')
        obj.delete()
        if primary:
            replacement = ProductImage.objects.filter(company=company, product_id=product_pk).order_by('sort_order', 'pk').first()
            if replacement:
                replacement.is_primary = True
                replacement.save(update_fields=['is_primary', 'updated_at'])
        transaction.on_commit(lambda: cleanup_file(storage, name))
        return product_pk
