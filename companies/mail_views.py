"""Company admin controls for outgoing document email."""

from base64 import urlsafe_b64encode
from hashlib import sha256
import secrets
from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from documents.services import record_audit

from .decorators import roles_required
from .mail_sender import (
    GMAIL_SEND_SCOPE, GOOGLE_AUTHORIZE_URL, MailSenderError, connect_gmail,
    gmail_setup_available, mail_setup_available, save_sender,
)
from .models import CompanyEmailSender, Membership

GMAIL_SESSION_KEY = "workspace_document_gmail"


class DomainSenderForm(forms.Form):
    sender_email = forms.EmailField(
        label="From address", widget=forms.EmailInput(attrs={"class": "form-control"}),
        help_text="Use an address on the domain you verified in Resend.",
    )
    api_key = forms.CharField(
        label="Resend API key", max_length=256,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
        help_text="Use a sending-only key for this domain.",
    )

    def clean_api_key(self):
        value = self.cleaned_data["api_key"]
        if not value.startswith("re_") or not value[3:] or any(char.isspace() for char in value):
            raise forms.ValidationError("Enter a Resend API key.")
        return value


def _audit_sender(request, description):
    record_audit(
        company=request.active_company, actor=request.user, event="DOCUMENT_EMAIL_SENDER_CHANGED",
        obj=request.active_company, description=description, request=request,
    )


@sensitive_post_parameters("api_key")
@sensitive_variables()
@roles_required(Membership.Role.ADMIN)
@never_cache
@require_http_methods(["GET", "POST"])
def document_email_settings(request):
    sender = CompanyEmailSender.objects.filter(company=request.active_company).first()
    can_connect = mail_setup_available()
    domain_form = DomainSenderForm(
        request.POST if request.method == "POST" else None,
        initial={"sender_email": sender.sender_email} if sender and sender.provider == CompanyEmailSender.Provider.RESEND else None,
    )
    if request.method == "POST" and can_connect and domain_form.is_valid():
        with transaction.atomic():
            save_sender(request.active_company, CompanyEmailSender.Provider.RESEND,
                        domain_form.cleaned_data["sender_email"], domain_form.cleaned_data["api_key"])
            _audit_sender(request, "Custom domain sender configured.")
        request.session.pop(GMAIL_SESSION_KEY, None)
        messages.success(request, "Custom domain sender saved.")
        return redirect("company_document_email")
    return render(request, "companies/document_email.html", {
        "sender": sender, "domain_form": domain_form, "can_connect": can_connect,
        "gmail_available": gmail_setup_available(),
    })


@roles_required(Membership.Role.ADMIN)
@require_POST
def gmail_start(request):
    if not gmail_setup_available():
        messages.error(request, "Google sign-in is not configured. Contact TechNext.")
        return redirect("company_document_email")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    request.session[GMAIL_SESSION_KEY] = {
        "state": state, "verifier": verifier, "membership": request.active_membership.pk,
        "started": timezone.now().timestamp(),
    }
    challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
    params = {
        "client_id": settings.GOOGLE_MAIL_CLIENT_ID, "redirect_uri": settings.GOOGLE_MAIL_REDIRECT_URI,
        "response_type": "code", "scope": f"openid email {GMAIL_SEND_SCOPE}", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
        "access_type": "offline", "prompt": "select_account consent",
    }
    return redirect(f"{GOOGLE_AUTHORIZE_URL}?{urlencode(params)}")


@sensitive_variables()
@roles_required(Membership.Role.ADMIN)
@never_cache
@require_GET
def gmail_callback(request):
    pending = request.session.get(GMAIL_SESSION_KEY)
    received_state = request.GET.get("state", "")
    if (not pending or not secrets.compare_digest(pending["state"].encode(), received_state.encode())
            or pending["membership"] != request.active_membership.pk):
        return HttpResponseBadRequest("This Gmail connection no longer matches the active workspace.")
    request.session.pop(GMAIL_SESSION_KEY, None)
    if timezone.now().timestamp() - pending["started"] > 600:
        messages.error(request, "The Gmail connection expired. Start again.")
    elif request.GET.get("error") or not request.GET.get("code"):
        messages.info(request, "Gmail connection was cancelled or denied.")
    elif not gmail_setup_available():
        messages.error(request, "Google sign-in is not configured. Contact TechNext.")
    else:
        try:
            email, token = connect_gmail(request.GET["code"], pending["verifier"])
            with transaction.atomic():
                save_sender(request.active_company, CompanyEmailSender.Provider.GMAIL, email, token)
                _audit_sender(request, "Gmail sender connected.")
        except MailSenderError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Gmail sender connected.")
    return redirect("company_document_email")


@roles_required(Membership.Role.ADMIN)
@require_POST
def use_portal_sender(request):
    with transaction.atomic():
        removed, _ = CompanyEmailSender.objects.filter(company=request.active_company).delete()
        if removed:
            _audit_sender(request, "Workspace sender switched to the portal sender.")
    request.session.pop(GMAIL_SESSION_KEY, None)
    messages.success(request, "Document emails will use the portal sender.")
    return redirect("company_document_email")
