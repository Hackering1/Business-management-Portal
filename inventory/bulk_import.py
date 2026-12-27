"""Preview and import catalogue identities, scoped to the active workspace."""
import csv
import hashlib
import io

from django.contrib import messages
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.validators import ProhibitNullCharactersValidator, validate_ipv46_address
from django.db import IntegrityError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .constants import ProductType
from accounts.network import client_ip
from documents.models import AuditEvent
from .models import Product, ProductCategory, UnitOfMeasure
from .permissions import MANAGERS, inventory_required
from .services import catalogue_write

HEADER = ("name", "sku", "category_code", "unit_code", "product_type")
MAX_ROWS = 250
MAX_CHARS = 100_000
SALT = "inventory.bulk-product-import.v1"


def _parse(raw):
    if len(raw) > MAX_CHARS:
        raise ValidationError("The input is too large. Split the catalogue into smaller batches.")
    if not raw.strip():
        raise ValidationError("Paste a header and at least one product.")
    first_line = raw.splitlines()[0]
    delimiter = "\t" if "\t" in first_line else ","
    try:
        reader = csv.reader(io.StringIO(raw), delimiter=delimiter, strict=True)
        headers = next(reader, [])
        if tuple(value.strip().lower().lstrip("\ufeff") for value in headers) != HEADER:
            raise ValidationError("Use exactly the five column headings shown in the example.")
        rows = []
        for values in reader:
            if not any(value.strip() for value in values):
                continue
            if len(values) != len(HEADER):
                raise ValidationError(f"Line {reader.line_num}: expected five columns.")
            rows.append((reader.line_num, tuple(value.strip() for value in values)))
            if len(rows) > MAX_ROWS:
                raise ValidationError(f"Import at most {MAX_ROWS} products at a time.")
    except csv.Error as exc:
        raise ValidationError("Unable to read the pasted data. Check the separators and quotes.") from exc
    if not rows:
        raise ValidationError("There are no product rows to import.")
    return rows


def _preview(raw, company):
    rows = _parse(raw)
    categories = {item.code: item for item in ProductCategory.objects.filter(company=company, is_active=True)}
    units = {item.code: item for item in UnitOfMeasure.objects.filter(company=company, is_active=True)}
    existing = list(Product.objects.filter(company=company).only(
        "name", "sku", "product_code", "category_id", "base_unit_id", "product_type", "is_active"
    ))
    by_sku = {item.sku.upper(): item for item in existing}
    by_code = {item.product_code.upper() for item in existing if item.product_code}
    by_name = {(item.category_id, item.name.strip().casefold()) for item in existing}
    seen_skus, seen_names = set(), set()
    results, products = [], []
    for line, (name, sku, category_code, unit_code, product_type) in rows:
        sku, category_code, unit_code, product_type = (v.upper() for v in (sku, category_code, unit_code, product_type))
        row = dict(line=line, name=name, sku=sku, category=category_code, unit=unit_code, product_type=product_type)
        errors = []
        category = categories.get(category_code)
        unit = units.get(unit_code)
        if not name:
            errors.append("Product name is required.")
        if not sku:
            errors.append("SKU is required.")
        if sku in seen_skus:
            errors.append("Duplicate SKU in this batch.")
        seen_skus.add(sku)
        if not category:
            errors.append("Select an active category code in this workspace.")
        if not unit:
            errors.append("Select an active unit code in this workspace.")
        if product_type not in ProductType.values:
            errors.append("Use a valid product type code.")
        name_key = (category.pk if category else None, name.casefold())
        if name_key in seen_names:
            errors.append("Duplicate name and category in this batch.")
        seen_names.add(name_key)
        item = by_sku.get(sku)
        if not errors and item:
            if (item.name == name and item.category_id == category.pk and item.base_unit_id == unit.pk
                    and item.product_type == product_type and item.is_active):
                results.append(dict(row, status="Skip", detail="Exact existing product; no changes."))
                continue
            errors.append("This SKU is already in use. Existing products are never overwritten.")
        if not errors and sku in by_code:
            errors.append("Another product already uses this value as its product code.")
        if not errors and name_key in by_name:
            errors.append("A product with this name and category already exists. Review it before importing.")
        if not errors:
            # Only three user-entered scalar fields remain after parsing. Validate
            # their actual model fields, including lengths, choices and SKU
            # validators. Tenant/active FK checks and identity conflicts are
            # checked against the preloaded catalogue above, not per-row SQL.
            # Other fields use safe model defaults; database constraints remain
            # authoritative in the atomic write below.
            product = Product(company=company, category=category, base_unit=unit,
                              name=name, sku=sku, product_type=product_type)
            try:
                ProhibitNullCharactersValidator()(name)
            except ValidationError as exc:
                errors.extend(exc.messages)
            for field in ("name", "sku", "product_type"):
                try:
                    setattr(product, field, Product._meta.get_field(field).clean(getattr(product, field), product))
                except ValidationError as exc:
                    errors.extend(exc.messages)
            if not errors:
                products.append(product)
        results.append(dict(row, status="Error" if errors else "Create", detail=" ".join(errors)))
    return results, products


def _save_products(request, company, products):
    """Create products and one audit event each in the existing catalogue lock.

    The allowed fields are validated in _preview and the entire batch is
    revalidated under the tenant write lock. Postgres enforces remaining
    unique, referential and check constraints. Never update existing rows.
    """
    if not products:
        return
    Product.objects.bulk_create(products, batch_size=MAX_ROWS)
    candidate = client_ip(request)
    try:
        validate_ipv46_address(candidate)
        ip_address = candidate
    except ValidationError:
        ip_address = None
    AuditEvent.objects.bulk_create([
        AuditEvent(company=company, actor=request.user, event="INVENTORY_CREATE",
                   object_type=product._meta.label, object_id=str(product.pk),
                   description=f"Product {product.pk} saved.", ip_address=ip_address)
        for product in products
    ], batch_size=MAX_ROWS)


def _proof(request, raw):
    return {
        "company": request.active_company.pk,
        "user": request.user.pk,
        "digest": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
    }


@inventory_required(*MANAGERS)
@require_http_methods(["GET", "POST"])
def bulk_product_import(request):
    raw, rows, errors, token = "", [], [], ""
    if request.method == "POST":
        raw = request.POST.get("catalogue", "").replace("\r\n", "\n").replace("\r", "\n")
        action = request.POST.get("action")
        try:
            if action == "import":
                try:
                    proof = signing.loads(request.POST.get("preview_token", ""), salt=SALT, max_age=900)
                except signing.BadSignature:
                    raise ValidationError("Preview the catalogue again before importing.")
                if proof != _proof(request, raw):
                    raise ValidationError("The catalogue or workspace changed. Preview the current data again.")
                with catalogue_write(request) as company:
                    rows, products = _preview(raw, company)
                    if any(row["status"] == "Error" for row in rows):
                        errors.append("Nothing saved. Resolve the row errors and preview again.")
                    else:
                        _save_products(request, company, products)
                if not errors:
                    messages.success(request, f"Product import complete: {len(products)} created, {len(rows) - len(products)} skipped. Existing products and stock were unchanged.")
                    return redirect("inventory_product_list")
            elif action == "preview":
                rows, products = _preview(raw, request.active_company)
                if not any(row["status"] == "Error" for row in rows):
                    token = signing.dumps(_proof(request, raw), salt=SALT)
                else:
                    errors.append("Resolve all row errors before importing.")
            else:
                raise ValidationError("Select Preview before importing.")
        except ValidationError as exc:
            errors.extend(exc.messages)
        except IntegrityError:
            errors.append("Nothing saved. A catalogue record changed during import. Preview and try again.")
    company = request.active_company
    return render(request, "inventory/product_import.html", {
        "raw": raw[:MAX_CHARS], "rows": rows, "errors": errors, "token": token,
        "create_count": sum(row["status"] == "Create" for row in rows),
        "skip_count": sum(row["status"] == "Skip" for row in rows),
        "error_count": sum(row["status"] == "Error" for row in rows),
        "categories": ProductCategory.objects.filter(company=company, is_active=True),
        "units": UnitOfMeasure.objects.filter(company=company, is_active=True),
        "product_types": ProductType.choices,
        "max_rows": MAX_ROWS,
    })
