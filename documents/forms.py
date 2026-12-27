from uuid import uuid4

from django import forms
from django.urls import reverse
from django.utils import timezone
from companies.constants import INDIAN_STATE_CHOICES, is_valid_gstin


class DocumentItemFormMixin:
    def __init__(self, *args, company=None, staff=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.inventory_company = company
        if 'product' not in self.fields:
            return
        from inventory.models import Product
        from inventory.permissions import enabled
        from django.db.models import Q
        existing = self.instance.product_id if self.instance.pk else None
        if company is None or (not enabled(company) and not existing):
            self.fields.pop('product')
            return
        qs = Product.objects.filter(company=company)
        self.fields['product'].queryset = qs.filter(Q(is_active=True) | Q(pk=existing)) if enabled(company) else qs.filter(pk=existing)
        self.fields['product'].required = False
        if not enabled(company) or (existing and not qs.filter(pk=existing,is_active=True).exists()):
            self.fields['product'].disabled = True
        self.fields['product'].widget.attrs.update({'class':'form-select','data-inventory-product':'true'})
        self.fields['product'].help_text = 'Optional catalogue product. Existing free-text services remain supported. Select a product to load defaults, then review them.'
        if company is not None and enabled(company):
            from django.forms import Select
            purchase = self._meta.model._meta.app_label == 'purchase_orders'
            class ProductSelect(Select):
                def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
                    option=super().create_option(name,value,label,selected,index,subindex,attrs)
                    item=getattr(value,'instance',None)
                    if item:
                        price=(None if staff else item.purchase_price) if purchase else item.selling_price
                        option['attrs'].update({'data-description':item.name,'data-hsn':item.hsn_code,'data-unit':item.base_unit.code,'data-gst':str(item.gst_rate),'data-price':str(price) if price is not None else ''})
                    return option
            field=self.fields['product'];field.queryset=field.queryset.select_related('base_unit');field.widget=ProductSelect(attrs={'class':'form-select','data-inventory-product':'true'},choices=field.choices)

    def clean(self):
        data = super().clean()
        product=data.get('product')
        if product:
            if product.company_id != getattr(self.inventory_company,'pk',None):
                self.add_error('product','Product must belong to the active company.')
            if data.get('unit') != product.base_unit.code:
                self.add_error('unit','Use the selected product base unit. Convert quantities to base units before saving.')
            quantity=data.get('quantity')
            if quantity is not None and not product.base_unit.allow_fractional and quantity != quantity.to_integral_value():
                self.add_error('quantity','This product requires a whole-number quantity.')
        return data

    def save(self, commit=True):
        item=super().save(commit=False)
        if 'product' in self.fields:
            item.product_sku=item.product.sku if item.product_id else ''
        if commit:
            item.save();self.save_m2m()
        return item

    class Meta:
        fields = ["product", "description", "hsn_sac", "quantity", "unit", "unit_price", "discount_percent", "gst_rate"]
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


class PartySelect(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        party = getattr(value, "instance", None)
        if party is not None:
            option["attrs"]["data-party-edit-url"] = reverse(f"{name}_edit", args=[party.pk])
        return option


class FinancialDocumentFormMixin:
    def configure_party_entry(self, name):
        self.party_field = name
        field = self.fields[name]
        if field.disabled:
            return
        field.required = False
        field.empty_label = f"Select an existing {name}"
        self.fields["party_entry"] = forms.ChoiceField(
            label=f"How to enter the {name}", required=False, initial="select",
            choices=[("select", f"Select existing {name}"), ("manual", f"Enter {name} manually")],
            widget=forms.RadioSelect,
        )
        self.fields["manual_party_name"] = forms.CharField(
            label=f"{name.capitalize()} name", max_length=200, required=False,
            widget=forms.TextInput(attrs={"class": "form-control"}),
        )
        self.fields["manual_party_email"] = forms.EmailField(
            label="Email", required=False, widget=forms.EmailInput(attrs={"class": "form-control"}),
        )
        self.fields["manual_party_gstin"] = forms.CharField(
            label="GSTIN", max_length=15, required=False, widget=forms.TextInput(attrs={"class": "form-control"}),
        )
        self.fields["manual_party_address"] = forms.CharField(
            label="Address", max_length=1000, required=False,
            widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}),
        )
        if self.is_bound and self.data.get("party_entry") == "manual":
            # A previously selected value can remain in a draft when switching modes.
            # Manual entry makes that dropdown irrelevant to the submission.
            self.data = self.data.copy()
            self.data.pop(name, None)

    def clean(self):
        data = super().clean()
        if "party_entry" not in self.fields:
            return data
        name = self.party_field
        if data.get("party_entry") == "manual":
            if not data.get("manual_party_name"):
                self.add_error("manual_party_name", f"Enter the {name} name.")
            gstin = (data.get("manual_party_gstin") or "").upper()
            if gstin and not is_valid_gstin(gstin):
                self.add_error("manual_party_gstin", "Enter a valid 15-character GSTIN.")
            elif gstin and self.fields[name].queryset.model.objects.filter(company=self.company, gstin=gstin).exists():
                self.add_error("manual_party_gstin", f"A {name} with this GSTIN already exists. Select it from the dropdown.")
            else:
                data["manual_party_gstin"] = gstin
        elif "party_entry" in data and not data.get(name) and name not in self.errors:
            self.add_error(name, f"Select a {name} or choose manual entry.")
        return data

    def attach_manual_party(self, document):
        if self.cleaned_data.get("party_entry") != "manual":
            return None
        name = self.party_field
        model = self.fields[name].queryset.model
        gstin = self.cleaned_data["manual_party_gstin"]
        if gstin and model.objects.filter(company=self.company, gstin=gstin).exists():
            raise forms.ValidationError(f"A {name} with this GSTIN already exists. Select it from the dropdown.")
        party = model.objects.create(
            company=self.company,
            name=self.cleaned_data["manual_party_name"],
            email=self.cleaned_data["manual_party_email"],
            gstin=gstin,
            address=self.cleaned_data["manual_party_address"],
        )
        setattr(document, name, party)
        return party

    def allow_party_edit(self):
        for name in ("client", "vendor"):
            field = self.fields.get(name)
            if field is not None:
                field.widget = PartySelect(attrs=field.widget.attrs, choices=field.choices)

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
        from companies.models import CompanyBranch
        branches = CompanyBranch.objects.filter(company=company, is_active=True)
        field = self.fields.get("branch")
        if field is not None:
            if not branches.exists() and not self.instance.branch_id:
                self.fields.pop("branch")
            else:
                from django.db.models import Q
                field.queryset = CompanyBranch.objects.filter(company=company).filter(Q(is_active=True) | Q(pk=self.instance.branch_id))
                class BillingBranchSelect(forms.Select):
                    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
                        option = super().create_option(name, value, label, selected, index, subindex, attrs)
                        branch = getattr(value, "instance", None)
                        if branch is not None:
                            option["attrs"]["data-billing-status"] = branch.billing_status
                        return option
                field.widget = BillingBranchSelect(
                    attrs={"class": "form-select", "data-branch-sales": "true" if self.instance._meta.app_label in ("invoices", "quotations") else "false"},
                    choices=field.choices,
                )
                field.empty_label = "Select billing branch"
                field.help_text = "Determines the billing address and GST registration. Pending branches support drafts only."
                field.required = branches.exists() or bool(self.instance.branch_id)
                if getattr(self.instance, "quotation_id", None) and self.instance.branch_id:
                    field.disabled = True
        if not self.instance.pk:
            self.initial.setdefault("document_date", timezone.localdate())
            if company and company.state_code and "branch" not in self.fields:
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
