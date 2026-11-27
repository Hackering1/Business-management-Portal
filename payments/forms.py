import uuid
from django import forms
from django.utils import timezone
from invoices.models import Invoice
from .models import InvoicePayment

class InvoicePaymentForm(forms.ModelForm):
    idempotency_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    class Meta:
        model = InvoicePayment
        fields = ["invoice", "payment_date", "amount", "method", "reference", "notes"]
        widgets = {
            "invoice": forms.Select(attrs={"class": "form-select"}),
            "payment_date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "amount": forms.NumberInput(attrs={"class": "form-control", "min": "0.01", "step": "0.01"}),
            "method": forms.Select(attrs={"class": "form-select"}),
            "reference": forms.TextInput(attrs={"class": "form-control"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }
    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["invoice"].queryset = Invoice.objects.filter(company=company, client__company=company, status=Invoice.Status.ISSUED).select_related("client").order_by("-document_date")
        self.fields["payment_date"].initial = timezone.localdate()
        invoice_id = self.data.get("invoice") or self.initial.get("invoice")
        if invoice_id:
            self.initial["invoice"] = invoice_id
