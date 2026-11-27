from django import forms
from django.core.exceptions import ValidationError


class ReportFilterForm(forms.Form):
    start_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}))
    end_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}))

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_date") or self.initial.get("start_date")
        end = cleaned.get("end_date") or self.initial.get("end_date")
        if start and end and start > end:
            raise ValidationError("Start date cannot be later than end date.")
        return cleaned
