from django import forms
from django.db.models import Q
from django.forms import inlineformset_factory
from clients.models import Client
from documents.forms import FinancialDocumentFormMixin, DocumentItemFormMixin
from .models import Invoice, InvoiceItem


class InvoiceForm(FinancialDocumentFormMixin, forms.ModelForm):
    class Meta(FinancialDocumentFormMixin.Meta):
        model = Invoice
        fields = ["branch", "client", "document_date", "due_date", "place_of_supply_state_code", "terms", "notes"]
        widgets = {
            **FinancialDocumentFormMixin.Meta.widgets,
            "client": forms.Select(attrs={"class": "form-select"}),
            "due_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
        }

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, company=company, **kwargs)
        client_queryset = Client.objects.filter(company=company)
        if self.instance.pk and self.instance.quotation_id:
            # Conversion preserves its originating client and the original quotation.
            self.fields["client"].disabled = True
        if self.instance.pk and self.instance.client_id:
            client_queryset = client_queryset.filter(Q(is_active=True) | Q(pk=self.instance.client_id))
        else:
            client_queryset = client_queryset.filter(is_active=True)
        self.fields["client"].queryset = client_queryset.order_by("name")

    def clean(self):
        cleaned = super().clean()
        due_date = cleaned.get("due_date")
        document_date = cleaned.get("document_date")
        if due_date and document_date and due_date < document_date:
            self.add_error("due_date", "Due date cannot be earlier than the invoice date.")
        return cleaned


class InvoiceItemForm(DocumentItemFormMixin, forms.ModelForm):
    class Meta(DocumentItemFormMixin.Meta):
        model = InvoiceItem



InvoiceItemFormSet = inlineformset_factory(
    Invoice, InvoiceItem, form=InvoiceItemForm,
    fields=DocumentItemFormMixin.Meta.fields, extra=1, can_delete=True,
    min_num=1, validate_min=True,
)
