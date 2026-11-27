from uuid import uuid4

from django import forms
from django.utils import timezone
from companies.constants import INDIAN_STATE_CHOICES


class DocumentItemFormMixin:
    class Meta:
        fields = ["description", "hsn_sac", "quantity", "unit", "unit_price", "discount_percent", "gst_rate"]
        widgets = {
            "description": forms.TextInput(attrs={"class": "form-control", "placeholder": "Item or service description"}),
            "hsn_sac": forms.TextInput(attrs={"class": "form-control"}),
            "quantity": forms.NumberInput(attrs={"class": "form-control", "min": "0.001", "step": "0.001"}),
            "unit": forms.TextInput(attrs={"class": "form-control"}),
            "unit_price": forms.NumberInput(attrs={"class": "form-control", "min": "0", "step": "0.01"}),
            "discount_percent": forms.NumberInput(attrs={"class": "form-control", "min": "0", "max": "100", "step": "0.01"}),
            "gst_rate": forms.NumberInput(attrs={"class": "form-control", "min": "0", "step": "0.01"}),
        }

    def clean_quantity(self):
        value = self.cleaned_data["quantity"]
        if value <= 0:
            raise forms.ValidationError("Quantity must be greater than zero.")
        return value

    def clean_unit_price(self):
        value = self.cleaned_data["unit_price"]
        if value < 0:
            raise forms.ValidationError("Unit price cannot be negative.")
        return value

    def clean_discount_percent(self):
        value = self.cleaned_data["discount_percent"]
        if value < 0 or value > 100:
            raise forms.ValidationError("Discount must be between 0 and 100 percent.")
        return value

    def clean_gst_rate(self):
        value = self.cleaned_data["gst_rate"]
        if value < 0 or value > 100:
            raise forms.ValidationError("GST rate must be between 0 and 100 percent.")
        return value


class FinancialDocumentFormMixin:
    class Meta:
        fields = ["document_date", "place_of_supply_state_code", "terms", "notes"]
        widgets = {
            "document_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "place_of_supply_state_code": forms.Select(attrs={"class": "form-select"}),
            "terms": forms.Textarea(attrs={"rows": 3, "class": "form-control"}),
            "notes": forms.Textarea(attrs={"rows": 2, "class": "form-control"}),
        }

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        if self.instance.pk:
            # The number embeds the financial year; keep its source date stable once allocated.
            self.fields["document_date"].disabled = True
        self.fields["place_of_supply_state_code"].choices = [("", "Select place of supply")] + INDIAN_STATE_CHOICES
        if not self.instance.pk:
            self.initial.setdefault("document_date", timezone.localdate())
            if company and company.state_code:
                self.initial.setdefault("place_of_supply_state_code", company.state_code)

class DocumentEmailForm(forms.Form):
    submission_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    recipient = forms.EmailField(widget=forms.EmailInput(attrs={"class": "form-control"}))
    cc = forms.CharField(required=False, max_length=1000, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional, comma-separated"}))
    subject = forms.CharField(max_length=255, widget=forms.TextInput(attrs={"class": "form-control"}))
    body = forms.CharField(required=False, widget=forms.Textarea(attrs={"class": "form-control", "rows": 5}))

    def clean_cc(self):
        from django.core.validators import validate_email
        value = self.cleaned_data.get("cc", "")
        addresses = [item.strip() for item in value.split(",") if item.strip()]
        if len(addresses) > 10:
            raise forms.ValidationError("Enter no more than 10 CC addresses.")
        for address in addresses:
            try:
                validate_email(address)
            except forms.ValidationError:
                raise forms.ValidationError(f"Invalid CC email address: {address}")
        return ", ".join(addresses)
