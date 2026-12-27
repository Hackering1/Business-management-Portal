"""Explicit tenant purge order; retain global user accounts and stored files."""
from django.apps import apps
from django.db import transaction
from django.core.exceptions import ValidationError

ORDER = (
    ('payments', 'InvoicePayment'), ('invoices', 'Invoice'),
    ('purchase_orders', 'PurchaseOrder'), ('quotations', 'Quotation'),
    ('enquiries', 'Enquiry'), ('clients', 'Client'), ('vendors', 'Vendor'),
    ('documents', 'AuditEvent'), ('documents', 'DocumentHistory'),
    ('documents', 'DocumentAttachment'), ('documents', 'DocumentPDFBlob'), ('documents', 'DocumentEmailLog'),
    ('documents', 'DocumentSequence'), ('companies', 'CompanyBranch'), ('companies', 'Membership'),
    ('companies', 'CompanyDocumentSettings'),
)

INVENTORY_RECORDS = ('ProductCategory', 'UnitOfMeasure', 'Product', 'ProductImage', 'Warehouse', 'WarehouseLocation', 'WarehouseAccess', 'ProductBatch', 'ProductUnit', 'StockBalance', 'StockDocument', 'StockLine', 'StockMovement', 'BillOfMaterial', 'BillOfMaterialItem', 'ProductionOrder')


def counts(company):
    order = ORDER + tuple(('inventory', name) for name in (*INVENTORY_RECORDS, 'InventorySettings'))
    return [(name, apps.get_model(app, name).objects.filter(company_id=company.pk).count()) for app, name in order]

@transaction.atomic
def purge(company):
    company = apps.get_model('companies', 'Company').objects.select_for_update().get(pk=company.pk)
    if any(apps.get_model('inventory', name).objects.filter(company_id=company.pk).exists() for name in INVENTORY_RECORDS):
        raise ValidationError('Company has Inventory catalogue or operational records. Permanent deletion is blocked; retain or suspend the company.')
    apps.get_model('inventory', 'InventorySettings').objects.filter(company_id=company.pk).delete()
    # SET_NULL would otherwise silently modify another tenant's quotation.
    if apps.get_model('quotations', 'Quotation').objects.filter(enquiry__company_id=company.pk).exclude(company_id=company.pk).exists():
        raise ValidationError('Cross-company reference detected. Deletion blocked.')
    for app, name in ORDER:
        apps.get_model(app, name).objects.filter(company_id=company.pk).delete()
    company.delete()
