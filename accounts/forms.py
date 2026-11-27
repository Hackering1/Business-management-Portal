from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm
from django.core.exceptions import ValidationError
from .network import client_ip
from .rate_limit import (
    AUTH_WINDOW_SECONDS, LOGIN_ACCOUNT_LIMIT, LOGIN_IP_LIMIT, RESET_EMAIL_LIMIT, RESET_GLOBAL_LIMIT,
    RESET_GLOBAL_WINDOW_SECONDS, RESET_IP_LIMIT, clear_successful_login, login_ip_key, login_key, reserve_attempt,
    reset_global_key, reset_ip_key, reset_key,
)
from django.contrib.auth import get_user_model
User = get_user_model()

THROTTLE_LOGIN_MESSAGE = "Too many unsuccessful sign-in attempts. Please wait 15 minutes before trying again."


def _resolve_account(identifier):
    """Return the user matching an email address or username, or None."""
    identifier = (identifier or "").strip()
    if not identifier:
        return None
    users = User.objects.only("pk", "username")
    if "@" in identifier:
        account = users.filter(email__iexact=identifier).first()
        if account is not None:
            return account
    return users.filter(username=identifier).first()


class ThrottledLoginMixin:
    """Brute-force protection shared by the portal and admin logins.

    Failures are counted per (client address, account) and, separately, per client
    address across all accounts. The account is the resolved user, so signing in with
    the email, the username or a different letter-case all share one budget.
    """
    throttled = False

    def clean(self):
        identifier = self.cleaned_data.get("username", "")
        if not identifier or not self.cleaned_data.get("password"):
            return super().clean()
        ip = client_ip(self.request)
        account = _resolve_account(identifier)
        account_ref = f"user:{account.pk}" if account else f"name:{(identifier or '').strip().lower()}"
        key = login_key(ip, account_ref)
        ip_key = login_ip_key(ip)
        if not reserve_attempt(
            (key, LOGIN_ACCOUNT_LIMIT, AUTH_WINDOW_SECONDS),
            (ip_key, LOGIN_IP_LIMIT, AUTH_WINDOW_SECONDS),
        ):
            self.throttled = True
            raise ValidationError(THROTTLE_LOGIN_MESSAGE, code="throttled")
        if account is not None and "@" in (identifier or ""):
            # Resolve email to the actual username before authenticate() runs.
            self.cleaned_data["username"] = account.get_username()
        result = super().clean()
        clear_successful_login(key, ip_key)
        return result


class PortalAuthenticationForm(ThrottledLoginMixin, AuthenticationForm):
    username = forms.CharField(label="Email or username", widget=forms.TextInput(attrs={"class":"form-control", "placeholder":"Email or username"}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"class":"form-control", "placeholder":"Password"}))


class ThrottledAdminAuthenticationForm(ThrottledLoginMixin, AdminAuthenticationForm):
    """Django admin login for platform operators."""

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not (user.is_superuser and user.is_platform_admin):
            raise self.get_invalid_login_error()


class ThrottledPasswordResetForm(PasswordResetForm):
    """Limit reset-link requests per source IP and normalized email address."""
    def __init__(self, *args, **kwargs):
        self.request = kwargs.pop("request", None)
        super().__init__(*args, **kwargs)

    def clean_email(self):
        # Django's PasswordResetForm defines no clean_email(), so read the field
        # value directly instead of calling a non-existent parent method.
        email = self.cleaned_data["email"]
        ip = client_ip(self.request)
        email_key, ip_key, global_key = reset_key(ip, email), reset_ip_key(ip), reset_global_key()
        if not reserve_attempt(
            (email_key, RESET_EMAIL_LIMIT, AUTH_WINDOW_SECONDS),
            (ip_key, RESET_IP_LIMIT, AUTH_WINDOW_SECONDS),
            (global_key, RESET_GLOBAL_LIMIT, RESET_GLOBAL_WINDOW_SECONDS),
        ):
            raise ValidationError("Too many password-reset requests. Please try again later.", code="throttled")
        return email
