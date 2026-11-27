"""Explicit tenant purge order; retain global user accounts and stored files."""
from django.apps import apps
from django.db import transaction
from django.core.exceptions import ValidationError

ORDER = (
    ('payments', 'InvoicePayment'), ('invoices', 'Invoice'),
    ('purchase_orders', 'PurchaseOrder'), ('quotations', 'Quotation'),
    ('enquiries', 'Enquiry'), ('clients', 'Client'), ('vendors', 'Vendor'),
    ('documents', 'AuditEvent'), ('documents', 'DocumentHistory'),
    ('documents', 'DocumentAttachment'), ('documents', 'DocumentEmailLog'),
    ('documents', 'DocumentSequence'), ('companies', 'Membership'),
    ('companies', 'CompanyDocumentSettings'),
)

def counts(company):
    return [(name, apps.get_model(app, name).objects.filter(company_id=company.pk).count()) for app, name in ORDER]

@transaction.atomic
def purge(company):
    # SET_NULL would otherwise silently modify another tenant's quotation.
    if apps.get_model('quotations', 'Quotation').objects.filter(enquiry__company_id=company.pk).exclude(company_id=company.pk).exists():
        raise ValidationError('Cross-company reference detected. Deletion blocked.')
    for app, name in ORDER:
        apps.get_model(app, name).objects.filter(company_id=company.pk).delete()
    company.delete()
