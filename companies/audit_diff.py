"""Human-readable before/after summaries of company settings changes for the audit trail (F-19).

Identity, tax, numbering and bank fields are logged with their old and new values (the bank
account number is masked to its last four characters). Free-text and presentation fields
only record that they changed, so the log never fills with long text.
"""

LOGGED_VALUE_FIELDS = (
    "name", "legal_name", "gstin", "state_code",
    "quotation_prefix", "purchase_order_prefix", "invoice_prefix", "number_padding",
    "bank_name", "bank_account_name", "bank_ifsc", "bank_branch",
)
MASKED_FIELDS = ("bank_account_number",)
BANK_FIELDS = ("bank_name", "bank_account_name", "bank_account_number", "bank_ifsc", "bank_branch")


def _mask(value):
    value = str(value or "")
    return f"****{value[-4:]}" if value else "(empty)"


def _show(field, value):
    if field in MASKED_FIELDS:
        return _mask(value)
    text = str(value) if value not in (None, "") else "(empty)"
    return text if len(text) <= 60 else text[:57] + "..."


def describe_changes(*forms, only=None):
    """Return a list like ``["bank_ifsc: 'A' -> 'B'", "address (changed)"]`` for the bound forms.

    Must be called *before* the forms are saved, while ``form.initial`` still holds old values.
    ``only`` limits the report to the given field names.
    """
    parts = []
    for form in forms:
        for field in form.changed_data:
            if only is not None and field not in only:
                continue
            if field in LOGGED_VALUE_FIELDS or field in MASKED_FIELDS:
                old = form.initial.get(field)
                new = form.cleaned_data.get(field)
                if str(old if old is not None else "") == str(new if new is not None else ""):
                    continue  # e.g. a lower-case GSTIN normalised to the stored upper-case value
                parts.append(f"{field}: {_show(field, old)} -> {_show(field, new)}")
            else:
                parts.append(f"{field} (changed)")
    return parts
