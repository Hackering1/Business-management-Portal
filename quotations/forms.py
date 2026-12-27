from django import forms
from django.db.models import Q
from django.forms import inlineformset_factory
from documents.forms import FinancialDocumentFormMixin, DocumentItemFormMixin
from clients.models import Client
from enquiries.models import visible_enquiries
from .models import Quotation, QuotationItem


class QuotationForm(FinancialDocumentFormMixin, forms.ModelForm):
    class Meta(FinancialDocumentFormMixin.Meta):
        model = Quotation
        fields = [
            "branch", "client", "enquiry", "subject", "enquiry_reference_number", "document_date",
            "valid_until", "place_of_supply_state_code", "terms", "notes",
        ]
        widgets = {
            **FinancialDocumentFormMixin.Meta.widgets,
            "subject": forms.TextInput(attrs={"class": "form-control"}),
            "enquiry_reference_number": forms.TextInput(attrs={"class": "form-control"}),
            "valid_until": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "client": forms.Select(attrs={"class": "form-select"}),
            "enquiry": forms.HiddenInput(),
        }

    def __init__(self, *args, company=None, staff_user=None, **kwargs):
        super().__init__(*args, company=company, **kwargs)
        client_queryset = Client.objects.filter(company=company)
        if self.instance.pk and self.instance.client_id:
            client_queryset = client_queryset.filter(Q(is_active=True) | Q(pk=self.instance.client_id) | Q(enquiries__company=company))
        else:
            client_queryset = client_queryset.filter(Q(is_active=True) | Q(enquiries__company=company))
        self.fields["client"].queryset = client_queryset.distinct().order_by("name")
        enquiries = visible_enquiries(company, staff_user)
        existing_enquiry = self.instance.enquiry_id if self.instance.pk else None
        if existing_enquiry and not enquiries.filter(pk=existing_enquiry).exists():
            # Preserve the existing association without disclosing an inaccessible enquiry.
            self.fields.pop("enquiry")
        else:
            self.fields["enquiry"].queryset = enquiries.select_related("client").order_by("-created_at")
            self.fields["enquiry"].required = False

    def clean(self):
        cleaned = super().clean()
        enquiry = cleaned.get("enquiry")
        client = cleaned.get("client")
        if enquiry and (cleaned.get("party_entry") == "manual" or (client and enquiry.client_id != client.pk)):
            if enquiry.pk == self.instance.enquiry_id:
                cleaned["enquiry"] = None
            else:
                self.add_error("enquiry", "The selected enquiry belongs to a different client.")
        valid_until = cleaned.get("valid_until")
        document_date = cleaned.get("document_date")
        if valid_until and document_date and valid_until < document_date:
            self.add_error("valid_until", "Validity date cannot be earlier than the quotation date.")
        return cleaned

    def save(self, commit=True):
        if self.instance.enquiry_id and "enquiry" not in self.fields and "client" in self.changed_data:
            self.instance.enquiry_id = None
        return super().save(commit=commit)


class QuotationItemForm(DocumentItemFormMixin, forms.ModelForm):
    class Meta(DocumentItemFormMixin.Meta):
        model = QuotationItem



QuotationItemFormSet = inlineformset_factory(
    Quotation, QuotationItem, form=QuotationItemForm,
    fields=DocumentItemFormMixin.Meta.fields, extra=1, can_delete=True,
    min_num=1, validate_min=True,
)
