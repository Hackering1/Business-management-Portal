from django.contrib import messages
from django.contrib.auth.views import LoginView, PasswordChangeView, PasswordResetView
from django.shortcuts import render
from django.urls import reverse_lazy
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from companies.constants import WORKSPACE_SIGNIN_COMPANY
from companies.forms import CompanySelectForm
from .forms import PortalAuthenticationForm

class PortalLoginView(LoginView):
    template_name = "registration/login.html"
    authentication_form = PortalAuthenticationForm
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["workspace_signin"] = WORKSPACE_SIGNIN_COMPANY in self.request.session
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        request = self.request
        company_id = request.session.pop(WORKSPACE_SIGNIN_COMPANY, None)
        if company_id is not None:
            if not request.user.is_platform_admin:
                memberships = CompanySelectForm(user=request.user).fields["membership"].queryset
                membership = memberships.filter(company_id=company_id).first()
                if membership is not None:
                    request.session["active_membership_id"] = membership.pk
                    return redirect("dashboard")
            messages.info(request, "This account does not have access to the selected workspace.")
        return response

class PortalPasswordResetView(PasswordResetView):
    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "request": self.request}


@login_required
def profile_redirect(request):
    return redirect("dashboard")


@login_required
def account_profile(request):
    """Read-only account summary; credentials change through the password form."""
    from companies.models import Membership
    memberships = (
        Membership.objects.filter(user=request.user, is_active=True, company__status="ACTIVE")
        .select_related("company").order_by("company__name")
    )
    return render(request, "accounts/profile.html", {"memberships": memberships})


class PortalPasswordChangeView(PasswordChangeView):
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("account_profile")

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for field in form.fields.values():
            field.widget.attrs.setdefault("class", "form-control")
        return form

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Your password has been updated.")
        return response
