"""Django email backend using Microsoft Graph app-only authentication.

A successful send means Graph accepted the request (HTTP 202), not that the
recipient's mailbox delivered or displayed the message.
"""
import base64
import logging
from email.mime.base import MIMEBase
from email.utils import parseaddr
from functools import lru_cache

import msal
import requests
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger(__name__)
GRAPH_SENDMAIL_URL = "https://graph.microsoft.com/v1.0/users/{sender}/sendMail"
MAX_JSON_ATTACHMENT_BYTES = 3 * 1024 * 1024


@lru_cache(maxsize=4)
def _confidential_client(tenant_id, client_id, client_secret):
    authority = f"https://login.microsoftonline.com/{tenant_id}"
    return msal.ConfidentialClientApplication(
        client_id=client_id, authority=authority, client_credential=client_secret
    )


class GraphEmailBackend(BaseEmailBackend):
    """Send Django EmailMessage objects through Microsoft Graph sendMail."""

    def _configuration(self):
        values = {
            "tenant_id": getattr(settings, "MS_GRAPH_TENANT_ID", "").strip(),
            "client_id": getattr(settings, "MS_GRAPH_CLIENT_ID", "").strip(),
            "client_secret": getattr(settings, "MS_GRAPH_CLIENT_SECRET", "").strip(),
            "sender": getattr(settings, "MS_GRAPH_SENDER_EMAIL", "").strip(),
            "scope": getattr(settings, "MS_GRAPH_SCOPE", "https://graph.microsoft.com/.default").strip(),
        }
        missing = [key for key, value in values.items() if not value]
        if missing:
            raise ImproperlyConfigured(
                "Microsoft Graph email configuration is incomplete: " + ", ".join(missing)
            )
        if values["scope"] != "https://graph.microsoft.com/.default":
            raise ImproperlyConfigured("MS_GRAPH_SCOPE must be https://graph.microsoft.com/.default.")
        return values

    @staticmethod
    def _recipients(addresses):
        result = []
        for display in addresses or []:
            address = parseaddr(display)[1]
            if address:
                result.append({"emailAddress": {"address": address}})
        return result

    @staticmethod
    def _attachment_payload(attachment):
        if isinstance(attachment, MIMEBase):
            name = attachment.get_filename() or "attachment"
            content_type = attachment.get_content_type()
            content = attachment.get_payload(decode=True) or b""
        else:
            name, content, content_type = attachment
            content_type = content_type or "application/octet-stream"
        if isinstance(content, str):
            content = content.encode("utf-8")
        if not isinstance(content, bytes):
            raise ValueError("Unsupported Microsoft Graph attachment content type.")
        if len(content) > MAX_JSON_ATTACHMENT_BYTES:
            raise ValueError(
                "An email attachment exceeds 3 MB. Microsoft Graph requires an upload-session "
                "workflow for larger attachments; this backend does not silently truncate files."
            )
        return {
            "@odata.type": "#microsoft.graph.fileAttachment",
            "name": str(name),
            "contentType": str(content_type),
            "contentBytes": base64.b64encode(content).decode("ascii"),
        }

    def _message_payload(self, message, sender):
        configured_sender = sender.lower()
        message_sender = parseaddr(message.from_email or settings.DEFAULT_FROM_EMAIL)[1]
        if message_sender.lower() != configured_sender:
            raise ValueError(
                "Django DEFAULT_FROM_EMAIL must match MS_GRAPH_SENDER_EMAIL; "
                "Graph sends from the configured mailbox."
            )

        content = message.body or ""
        content_type = "HTML" if getattr(message, "content_subtype", "plain") == "html" else "Text"
        for alternative in getattr(message, "alternatives", []) or []:
            alt_content, alt_type = alternative[:2]
            if alt_type == "text/html":
                content, content_type = alt_content, "HTML"
                break

        graph_message = {
            "subject": message.subject or "",
            "body": {"contentType": content_type, "content": content},
            "toRecipients": self._recipients(message.to),
        }
        cc = self._recipients(message.cc)
        bcc = self._recipients(message.bcc)
        reply_to = self._recipients(message.reply_to)
        if cc:
            graph_message["ccRecipients"] = cc
        if bcc:
            graph_message["bccRecipients"] = bcc
        if reply_to:
            graph_message["replyTo"] = reply_to
        attachments = [self._attachment_payload(item) for item in (message.attachments or [])]
        if attachments:
            graph_message["attachments"] = attachments
        return {"message": graph_message, "saveToSentItems": True}

    def send_messages(self, email_messages):
        if not email_messages:
            return 0
        config = self._configuration()
        client = _confidential_client(config["tenant_id"], config["client_id"], config["client_secret"])
        token_result = client.acquire_token_for_client(scopes=[config["scope"]])
        access_token = token_result.get("access_token")
        if not access_token:
            # Do not log or expose credentials/token response contents.
            error_code = token_result.get("error", "authentication_error")
            logger.error("Microsoft Graph token acquisition failed (%s).", error_code)
            raise RuntimeError(f"Microsoft Graph authentication failed ({error_code}).")

        sent_count = 0
        endpoint = GRAPH_SENDMAIL_URL.format(sender=config["sender"])
        headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
        timeout = getattr(settings, "EMAIL_TIMEOUT", 20)
        for message in email_messages:
            if not self._recipients(message.to):
                logger.warning("Skipping email with no To recipients.")
                continue
            payload = self._message_payload(message, config["sender"])
            try:
                response = requests.post(endpoint, headers=headers, json=payload, timeout=timeout)
            except requests.RequestException as exc:
                logger.error("Microsoft Graph email request failed (%s).", type(exc).__name__)
                if self.fail_silently:
                    continue
                raise RuntimeError("Microsoft Graph email request failed.") from exc
            if response.status_code != 202:
                logger.error("Microsoft Graph sendMail returned HTTP %s.", response.status_code)
                if self.fail_silently:
                    continue
                raise RuntimeError(f"Microsoft Graph sendMail failed (HTTP {response.status_code}).")
            sent_count += 1
        return sent_count
