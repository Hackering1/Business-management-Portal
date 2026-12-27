"""Billing identity and GST rules for branch-scoped commercial documents."""
from companies.models import CompanyBranch
from companies.constants import INDIAN_STATE_CHOICES, is_valid_gstin


def update_branch_snapshot(document, *, creating=False):
    if not document.branch_id:
        if CompanyBranch.objects.filter(company_id=document.company_id, is_active=True).exists():
            raise ValueError("Select an active billing branch.")
        document.branch_snapshot = {}
        return
    branch = CompanyBranch.objects.filter(pk=document.branch_id, company_id=document.company_id, is_active=True).select_related("company").first()
    if not branch:
        raise ValueError("Select an active billing branch belonging to this company.")
    branch.clean()
    document.branch_snapshot = branch.billing_snapshot()
    if document._meta.app_label == "purchase_orders" and not document.delivery_address:
        document.delivery_address = branch.address


def ensure_branch_issuable(document):
    if not document.branch_id:
        if CompanyBranch.objects.filter(company_id=document.company_id, is_active=True).exists():
            raise ValueError("Select a billing branch and save this draft before issuing.")
        return  # Companies without branches retain their original workflow.
    branch = CompanyBranch.objects.filter(pk=document.branch_id, company_id=document.company_id, is_active=True).select_related("company").first()
    if not branch or document.branch_snapshot != branch.billing_snapshot():
        raise ValueError("Billing branch has changed or is inactive. Review and save the draft again.")
    if document.branch_billing_pending:
        raise ValueError("Confirm this branch's GST registration in Company settings before issuing documents.")
    if branch.billing_status == CompanyBranch.BillingStatus.REGISTERED and (
        not is_valid_gstin(branch.gstin) or branch.gstin[:2] != branch.state_code
    ):
        raise ValueError("The branch GSTIN does not match its state.")


def tax_origin(document, item):
    if not document.branch_id:
        return document.company.state_code
    identity = document.branch_snapshot
    if not item.gst_rate:
        return identity.get("state_code", "")
    if document._meta.app_label == "purchase_orders":
        gstin = (document.vendor.gstin or "").strip().upper()
        if not is_valid_gstin(gstin) or gstin[:2] not in dict(INDIAN_STATE_CHOICES):
            raise ValueError("A GST-bearing branch purchase order needs a supplier GSTIN with a valid state code.")
        return gstin[:2]
    if identity.get("billing_status") != CompanyBranch.BillingStatus.REGISTERED:
        raise ValueError("GST cannot be charged on sales until the branch's GST registration is confirmed.")
    return identity.get("state_code", "")
