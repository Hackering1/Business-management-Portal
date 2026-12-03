import logging

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from .constants import ProductType
from .forms import CategoryForm, ProductForm, ProductImageForm, SettingsForm, UnitForm
from .models import InventorySettings, Product, ProductCategory, ProductImage, UnitOfMeasure
from .permissions import ADMIN, MANAGERS, inventory_required
from .selectors import can_manage, catalogue
from .services import add_image, catalogue_write, remove_image, save_catalogue, set_activation, set_active

logger = logging.getLogger(__name__)


@inventory_required()
@require_GET
def index(request):
    return redirect('inventory_operation_dashboard')


@inventory_required(ADMIN, activation=False)
@require_http_methods(['GET', 'POST'])
def settings(request):
    obj = InventorySettings.objects.filter(company=request.active_company).first()
    form = SettingsForm(request.POST if request.method == 'POST' else None, instance=obj)
    if request.method == 'POST' and form.is_valid():
        try:
            set_activation(request, form.cleaned_data['is_enabled'], form.cleaned_data['manufacturing_enabled'])
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, 'Inventory settings saved.')
            return redirect('inventory_settings')
    return render(request, 'inventory/settings.html', {'form': form})


def _filters(request, qs, fields):
    query = request.GET.get('q', '').strip()[:200]
    status = request.GET.get('status', '')
    if query:
        search = Q()
        for field in fields:
            search |= Q(**{field + '__icontains': query})
        qs = qs.filter(search)
    if can_manage(request) and status in ('active', 'inactive'):
        qs = qs.filter(is_active=(status == 'active'))
    return qs, {'query': query, 'status_filter': status, 'can_manage': can_manage(request)}


@inventory_required()
@require_GET
def product_list(request):
    qs = catalogue(request, Product).select_related('category', 'base_unit')
    if not can_manage(request):
        qs = qs.defer('purchase_price')
    qs, ctx = _filters(request, qs, ['name', 'sku', 'product_code', 'hsn_code'])
    category = request.GET.get('category', '')
    kind = request.GET.get('type', '')
    categories = catalogue(request, ProductCategory)
    if category.isascii() and category.isdecimal() and len(category) <= 18:
        qs = qs.filter(category_id=int(category), category__company=request.active_company)
    if kind in ProductType.values:
        qs = qs.filter(product_type=kind)
    ctx.update(page_obj=Paginator(qs, 25).get_page(request.GET.get('page')), categories=categories,
               product_types=ProductType.choices, category_filter=category, type_filter=kind)
    return render(request, 'inventory/product_list.html', ctx)


@inventory_required()
@require_GET
def product_detail(request, pk):
    qs = catalogue(request, Product).select_related('category', 'base_unit')
    if not can_manage(request):
        qs = qs.defer('purchase_price')
    product = get_object_or_404(qs, pk=pk)
    images = ProductImage.objects.filter(company=request.active_company, product=product)
    return render(request, 'inventory/product_detail.html', {'product': product, 'images': images, 'can_manage': can_manage(request)})


CATALOGUE = {
    'product': (Product, ProductForm, 'Product'),
    'category': (ProductCategory, CategoryForm, 'Category'),
    'unit': (UnitOfMeasure, UnitForm, 'Unit of measure'),
}


CATALOGUE_CONSTRAINT_FIELDS = {
    'inv_product_sku_uq': 'sku',
    'inv_product_code_uq': 'product_code',
    'inv_cat_code_uq': 'code',
    'inv_unit_code_uq': 'code',
    'inv_product_cat_tenant_fk': 'category',
    'inv_product_unit_tenant_fk': 'base_unit',
}


def _form_error(form, exc):
    if isinstance(exc, ValidationError):
        if hasattr(exc, 'error_dict'):
            for name, errors in exc.error_dict.items():
                for error in errors:
                    form.add_error(name if name in form.fields else None, error)
        else:
            form.add_error(None, exc)
        return
    constraint = getattr(getattr(exc.__cause__, 'diag', None), 'constraint_name', None)
    field = CATALOGUE_CONSTRAINT_FIELDS.get(constraint)
    if field in form.fields:
        message = ('That code is already in use in this workspace. Choose another.'
                   if field in ('sku', 'product_code', 'code') else 'Select an available record in this workspace.')
        form.add_error(field, message)
    elif constraint == 'inv_product_type_valid' and 'product_type' in form.fields:
        logger.error('Database rejected a validated inventory product type; check the applied Inventory migrations.')
        form.add_error('product_type', 'This product type is unavailable until the inventory database is updated. Ask your portal administrator to check the release migrations.')
    else:
        logger.error('Inventory save failed for %s (database constraint %s).', type(form).__name__, constraint or 'unavailable')
        form.add_error(None, 'The record could not be saved. Your entries are still here. If the problem continues, contact your portal administrator.')


@inventory_required(*MANAGERS)
@require_http_methods(['GET', 'POST'])
def edit_record(request, kind, pk=None):
    model, form_class, label = CATALOGUE[kind]
    list_url = f'inventory_{kind}_list'
    return_to_product = kind in ('category', 'unit') and pk is None and request.GET.get('setup') == 'product'
    form = None
    if request.method == 'POST':
        try:
            with catalogue_write(request) as company:
                obj = get_object_or_404(model.objects.filter(company=company), pk=pk) if pk is not None else None
                form = form_class(request.POST, company=company, instance=obj)
                if form.is_valid():
                    saved = save_catalogue(request, form)
                else:
                    saved = None
            if saved is not None:
                messages.success(request, f'{label} saved.')
                if kind == 'product':
                    return redirect('inventory_product_detail', pk=saved.pk)
                return redirect('inventory_product_create' if return_to_product else list_url)
        except (ValidationError, IntegrityError) as exc:
            if form is None:
                raise
            _form_error(form, exc)
    else:
        obj = get_object_or_404(model.objects.filter(company=request.active_company), pk=pk) if pk is not None else None
        form = form_class(company=request.active_company, instance=obj)
    context = {
        'form': form, 'title': f'{"Edit" if pk is not None else "Add"} {label.lower()}',
        'cancel_url': 'inventory_product_create' if return_to_product else list_url,
        'return_to_product': return_to_product,
    }
    if kind == 'product' and pk is None:
        context['needs_category'] = not form.fields['category'].queryset.exists()
        context['needs_unit'] = not form.fields['base_unit'].queryset.exists()
    return render(request, f'inventory/{kind}_form.html', context)


@inventory_required()
@require_GET
def master_list(request, kind):
    model, _, label = CATALOGUE[kind]
    qs = catalogue(request, model)
    if kind == 'category':
        qs = qs.select_related('parent')
    qs, ctx = _filters(request, qs, ['name', 'code'])
    ctx.update(page_obj=Paginator(qs, 25).get_page(request.GET.get('page')), kind=kind,
               title='Categories' if kind == 'category' else 'Units of measure', label=label,
               create_url=f'inventory_{kind}_create', edit_url=f'inventory_{kind}_edit',
               deactivate_url=f'inventory_{kind}_deactivate', reactivate_url=f'inventory_{kind}_reactivate')
    return render(request, f'inventory/{kind}_list.html', ctx)


@inventory_required(*MANAGERS)
@require_POST
def change_status(request, kind, pk, active):
    model, _, label = CATALOGUE[kind]
    try:
        set_active(request, model, pk, active)
        messages.success(request, f'{label} status saved.')
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    except IntegrityError:
        messages.error(request, 'The database rejected this change. Refresh and try again.')
    return redirect('inventory_product_detail', pk=pk) if kind == 'product' else redirect(f'inventory_{kind}_list')


@inventory_required(*MANAGERS)
@require_http_methods(['GET', 'POST'])
def image_add(request, pk):
    product = get_object_or_404(Product.objects.filter(company=request.active_company), pk=pk)
    form = ProductImageForm(request.POST if request.method == 'POST' else None, request.FILES if request.method == 'POST' else None,
                            instance=ProductImage(company=request.active_company, product=product))
    if request.method == 'POST' and form.is_valid():
        try:
            add_image(request, pk, form)
        except (ValidationError, IntegrityError) as exc:
            _form_error(form, exc)
        else:
            messages.success(request, 'Product image added.')
            return redirect('inventory_product_detail', pk=pk)
    return render(request, 'inventory/product_image_form.html', {'form': form, 'product': product})


@inventory_required()
@require_GET
def image_view(request, pk):
    qs = ProductImage.objects.filter(company=request.active_company, product__company=request.active_company)
    if not can_manage(request):
        qs = qs.filter(product__is_active=True)
    obj = get_object_or_404(qs, pk=pk)
    try:
        response = FileResponse(obj.image.open('rb'), content_type='image/png', filename='product.png')
    except (OSError, ValueError):
        raise Http404('Image unavailable.')
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@inventory_required(*MANAGERS)
@require_POST
def image_remove(request, pk):
    product_pk = remove_image(request, pk)
    messages.success(request, 'Product image removed.')
    return redirect('inventory_product_detail', pk=product_pk)
