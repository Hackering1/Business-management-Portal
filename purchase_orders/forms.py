from django import forms
from django.db.models import Q
from django.forms import inlineformset_factory
from documents.forms import FinancialDocumentFormMixin, DocumentItemFormMixin
from vendors.models import Vendor
from .models import PurchaseOrder, PurchaseOrderItem


class PurchaseOrderForm(FinancialDocumentFormMixin, forms.ModelForm):
    class Meta(FinancialDocumentFormMixin.Meta):
        model = PurchaseOrder
        fields = ["branch", "vendor", "document_date", "expected_delivery_date", "place_of_supply_state_code", "delivery_address", "terms", "notes"]
        widgets = {
            **FinancialDocumentFormMixin.Meta.widgets,
            "vendor": forms.Select(attrs={"class": "form-select"}),
            "expected_delivery_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "delivery_address": forms.Textarea(attrs={"rows": 2, "class": "form-control"}),
        }

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, company=company, **kwargs)
        vendor_queryset = Vendor.objects.filter(company=company)
        if self.instance.pk and self.instance.vendor_id:
            vendor_queryset = vendor_queryset.filter(Q(is_active=True) | Q(pk=self.instance.vendor_id))
        else:
            vendor_queryset = vendor_queryset.filter(is_active=True)
        self.fields["vendor"].queryset = vendor_queryset.order_by("name")

    def clean(self):
        cleaned = super().clean()
        delivery = cleaned.get("expected_delivery_date")
        document_date = cleaned.get("document_date")
        if delivery and document_date and delivery < document_date:
            self.add_error("expected_delivery_date", "Expected delivery date cannot be earlier than the PO date.")
        return cleaned


class PurchaseOrderItemForm(DocumentItemFormMixin, forms.ModelForm):
    class Meta(DocumentItemFormMixin.Meta):
        model = PurchaseOrderItem



PurchaseOrderItemFormSet = inlineformset_factory(
    PurchaseOrder, PurchaseOrderItem, form=PurchaseOrderItemForm,
    fields=DocumentItemFormMixin.Meta.fields, extra=1, can_delete=True,
    min_num=1, validate_min=True,
)
