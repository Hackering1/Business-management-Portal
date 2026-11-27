from django import forms
from .models import Client
from companies.constants import is_valid_gstin
class ClientForm(forms.ModelForm):
    class Meta:
        model = Client
        fields = ["name", "contact_person", "email", "phone", "gstin", "address", "notes", "is_active"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3}), "notes": forms.Textarea(attrs={"rows": 3})}
    def __init__(self, *args, company=None, **kwargs):
        self.company = company
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.widget.attrs.setdefault("class", "form-check-input" if name == "is_active" else "form-control")
    def clean_gstin(self):
        value = (self.cleaned_data.get("gstin") or "").strip().upper()
        previous = (self.instance.gstin or "").strip().upper() if self.instance.pk else ""
        if value and value != previous and not is_valid_gstin(value): raise forms.ValidationError("Enter a valid 15-character GSTIN.")
        if value and self.company and Client.objects.filter(company=self.company, gstin=value).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("A client with this GSTIN already exists in this company.")
        return value
