"""Company-scoped billing branch management. Only admins can change billing registrations."""
from django import forms
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_safe
from documents.services import record_audit
from inventory.operational_models import Warehouse
from .decorators import roles_required
from .models import Company, CompanyBranch, Membership


class BranchForm(forms.ModelForm):
    class Meta:
        model = CompanyBranch
        fields = ["name", "code", "address", "phone", "email", "state_code",
                  "billing_status", "gstin", "warehouse", "is_active"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.company = company
        self.fields["warehouse"].queryset = Warehouse.objects.filter(company=company, is_active=True)
        self.fields["warehouse"].help_text = "Optional stock location reference. This does not post or transfer stock."
        self.fields["gstin"].help_text = "Enter only the verified registration belonging to this branch. Pending branches cannot issue documents."
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs["class"] = "form-check-input"
            else:
                field.widget.attrs["class"] = "form-select" if isinstance(field.widget, forms.Select) else "form-control"

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if CompanyBranch.objects.filter(company=self.instance.company, code=code).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This branch code already exists.")
        return code


@require_safe
@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
def branches(request):
    return render(request, "companies/branches.html", {
        "branches": CompanyBranch.objects.filter(company=request.active_company).select_related("warehouse"),
        "can_edit": request.active_membership.role == Membership.Role.ADMIN,
    })


@require_http_methods(["GET", "POST"])
@roles_required(Membership.Role.ADMIN)
def branch_edit(request, pk=None):
    company = request.active_company
    try:
        with transaction.atomic():
            if request.method == "POST":
                company = Company.objects.select_for_update(no_key=True).get(pk=company.pk)
            instance = get_object_or_404(CompanyBranch, company=company, pk=pk) if pk else CompanyBranch(company=company)
            form = BranchForm(request.POST if request.method == "POST" else None, instance=instance, company=company)
            if request.method == "POST" and form.is_valid():
                branch = form.save()
                record_audit(company=company, actor=request.user,
                             event="BILLING_BRANCH_UPDATED" if pk else "BILLING_BRANCH_CREATED",
                             obj=branch, description=f"Billing branch {branch.code} saved; registration status {branch.billing_status}.",
                             request=request)
                messages.success(request, "Billing branch saved.")
                return redirect("company_branches")
    except IntegrityError:
        form.add_error(None, "The branch code or warehouse is already assigned. Review your selection.")
    return render(request, "companies/branch_form.html", {"form": form, "editing": bool(pk)})
