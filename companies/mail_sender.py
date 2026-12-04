"""Mail transports for workspace document senders. Credentials stay server-side."""

from base64 import b64encode, urlsafe_b64encode
import json

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
import requests

from .models import CompanyEmailSender

GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
RESEND_SEND_URL = "https://api.resend.com/emails"


class MailSenderError(Exception):
    """A known credential or provider rejection before an email was accepted."""


def _cipher():
    try:
        return Fernet(settings.DOCUMENT_EMAIL_ENCRYPTION_KEY)
    except (TypeError, ValueError) as exc:
        raise MailSenderError("Workspace email setup is unavailable. Contact TechNext.") from exc


def mail_setup_available():
    try:
        _cipher()
    except MailSenderError:
        return False
    return True


def gmail_setup_available():
    return mail_setup_available() and all((
        settings.GOOGLE_MAIL_CLIENT_ID,
        settings.GOOGLE_MAIL_CLIENT_SECRET,
        settings.GOOGLE_MAIL_REDIRECT_URI,
    ))


def save_sender(company, provider, email, secret):
    context = [company.pk, provider, email, secret]
    credential = _cipher().encrypt(json.dumps(context).encode()).decode()
    sender, _ = CompanyEmailSender.objects.update_or_create(
        company=company,
        defaults={"provider": provider, "sender_email": email, "encrypted_credential": credential},
    )
    return sender


def _secret(sender):
    try:
        context = json.loads(_cipher().decrypt(sender.encrypted_credential.encode()))
    except (InvalidToken, ValueError, TypeError) as exc:
        raise MailSenderError("Reconnect this workspace sender.") from exc
    if not isinstance(context, list) or len(context) != 4 or context[:3] != [
        sender.company_id, sender.provider, sender.sender_email,
    ] or not isinstance(context[3], str) or not context[3]:
        raise MailSenderError("Reconnect this workspace sender.")
    return context[3]


def _response_data(response, rejection):
    if not 200 <= response.status_code < 300:
        raise MailSenderError(rejection)
    try:
        data = response.json()
    except ValueError as exc:
        raise MailSenderError(rejection) from exc
    if not isinstance(data, dict):
        raise MailSenderError(rejection)
    return data


def _google_token(**form):
    try:
        response = requests.post(
            GOOGLE_TOKEN_URL,
            data={"client_id": settings.GOOGLE_MAIL_CLIENT_ID,
                  "client_secret": settings.GOOGLE_MAIL_CLIENT_SECRET, **form},
            timeout=settings.EMAIL_TIMEOUT, allow_redirects=False,
        )
    except requests.RequestException:
        raise MailSenderError("Google could not be reached. Try again.") from None
    data = _response_data(response, "Google did not authorize this workspace sender. Reconnect Gmail.")
    if not isinstance(data.get("access_token"), str) or not data["access_token"]:
        raise MailSenderError("Google did not return a usable access token.")
    return data


def connect_gmail(code, verifier):
    tokens = _google_token(
        grant_type="authorization_code", code=code, code_verifier=verifier,
        redirect_uri=settings.GOOGLE_MAIL_REDIRECT_URI,
    )
    scope = tokens.get("scope")
    if not isinstance(scope, str) or GMAIL_SEND_SCOPE not in scope.split():
        raise MailSenderError("Allow Gmail sending access when connecting the account.")
    refresh_token = tokens.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        raise MailSenderError("Google did not grant ongoing access. Reconnect Gmail.")
    try:
        response = requests.get(
            GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {tokens['access_token']}"},
            timeout=settings.EMAIL_TIMEOUT, allow_redirects=False,
        )
    except requests.RequestException:
        raise MailSenderError("Google could not confirm the sender address. Try again.") from None
    profile = _response_data(response, "Google could not confirm the sender address.")
    email = profile.get("email")
    if profile.get("email_verified") is not True or not isinstance(email, str) or len(email) > 254:
        raise MailSenderError("Choose a Google account with a verified email address.")
    try:
        validate_email(email)
    except ValidationError:
        raise MailSenderError("Google returned an invalid sender address.") from None
    return email, refresh_token


def send_document_message(sender, message, filename, pdf_bytes):
    secret = _secret(sender)
    if sender.provider == CompanyEmailSender.Provider.GMAIL:
        if not gmail_setup_available():
            raise MailSenderError("Gmail is not configured. Contact TechNext.")
        access_token = _google_token(grant_type="refresh_token", refresh_token=secret)["access_token"]
        endpoint = GMAIL_SEND_URL
        bearer = access_token
        payload = {"raw": urlsafe_b64encode(message.message().as_bytes()).decode("ascii")}
    elif sender.provider == CompanyEmailSender.Provider.RESEND:
        endpoint = RESEND_SEND_URL
        bearer = secret
        payload = {
            "from": sender.sender_email, "to": message.to, "subject": message.subject, "text": message.body,
            "attachments": [{"filename": filename, "content": b64encode(pdf_bytes).decode("ascii")}],
        }
        if message.cc:
            payload["cc"] = message.cc
    else:
        raise MailSenderError("Unsupported workspace email provider.")

    response = requests.post(
        endpoint, json=payload, headers={"Authorization": f"Bearer {bearer}"},
        timeout=settings.EMAIL_TIMEOUT, allow_redirects=False,
    )
    if response.status_code >= 500:
        raise OSError("The email provider returned a server error.")
    if not 200 <= response.status_code < 300:
        raise MailSenderError("The email provider rejected the request. Check the workspace sender settings.")
    try:
        receipt = response.json()
    except ValueError as exc:
        raise OSError("No email submission receipt.") from exc
    if not isinstance(receipt, dict) or not receipt.get("id"):
        raise OSError("No email submission receipt.")
