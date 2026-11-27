from dataclasses import dataclass

from companies.constants import INDIAN_STATE_CHOICES
DOCUMENT_TYPES = {
    "QUOTATION": "QT",
    "PURCHASE_ORDER": "PO",
    "INVOICE": "INV",
}


@dataclass(frozen=True)
class DocumentPolicy:
    model_label: str
    document_type: str
    party_field: str
    email_statuses: frozenset


FINANCIAL_DOCUMENTS = {
    "quotation": DocumentPolicy("quotations.Quotation", "QUOTATION", "client", frozenset({"ISSUED", "ACCEPTED"})),
    "purchase_order": DocumentPolicy("purchase_orders.PurchaseOrder", "PURCHASE_ORDER", "vendor", frozenset({"ISSUED", "ACKNOWLEDGED"})),
    "invoice": DocumentPolicy("invoices.Invoice", "INVOICE", "client", frozenset({"ISSUED"})),
}


def company_documents(model, party_field, company):
    return model.objects.filter(company=company, **{f"{party_field}__company": company})
