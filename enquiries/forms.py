from django import forms
from companies.models import Membership
from .models import Enquiry
class EnquiryForm(forms.ModelForm):
 class Meta:
  model=Enquiry; fields=["title","client","description","source","status","priority","expected_value","expected_close_date","assigned_to"]; widgets={"description":forms.Textarea(attrs={"rows":4}),"expected_close_date":forms.DateInput(attrs={"type":"date"}),"expected_value":forms.NumberInput(attrs={"min":"0","step":"0.01"})}
 def __init__(self,*args,company=None,**kwargs):
  super().__init__(*args,**kwargs); self.company=company
  self.fields["client"].queryset=self.fields["client"].queryset.filter(company=company,is_active=True)
  member_ids=Membership.objects.filter(company=company,is_active=True,user__is_active=True).values_list("user_id",flat=True)
  self.fields["assigned_to"].queryset=self.fields["assigned_to"].queryset.filter(pk__in=member_ids).order_by("full_name","username"); self.fields["assigned_to"].required=False
  for field in self.fields.values(): field.widget.attrs.setdefault("class","form-control" if not isinstance(field.widget,forms.Select) else "form-select")
 def clean_expected_value(self):
  value=self.cleaned_data.get("expected_value")
  if value is not None and value<0: raise forms.ValidationError("Expected value cannot be negative.")
  return value
 def clean(self):
  cleaned=super().clean(); client=cleaned.get("client"); assignee=cleaned.get("assigned_to")
  if client and client.company_id!=self.company.pk: self.add_error("client","Select a client belonging to the active company.")
  if assignee and not Membership.objects.filter(user=assignee,company=self.company,is_active=True).exists(): self.add_error("assigned_to","Select an active member of this company.")
  return cleaned
