import logging

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone
from requests.exceptions import RequestException

from companies.mail_sender import MailSenderError, send_document_message
from companies.models import CompanyEmailSender

from .constants import FINANCIAL_DOCUMENTS
from .models import DocumentAttachment, DocumentEmailLog
from .services import record_audit

logger = logging.getLogger(__name__)


def send_financial_document_email(document, app_name, actor, recipient, subject, body, cc=None, *, submission_key=None):
    """Claim one submission in the database before contacting the mail provider."""
    policy = FINANCIAL_DOCUMENTS.get(app_name)
    if policy is None:
        raise ValueError("Unsupported document type.")
    content_type = ContentType.objects.get_for_model(document.__class__)
    payload = {
        "content_type": content_type,
        "object_id": document.pk,
        "document_type": policy.document_type,
        "recipient": recipient,
        "subject": subject,
        "body": body,
        "cc": cc or "",
    }
    with transaction.atomic():
        document = type(document).objects.select_for_update().get(pk=document.pk, company=document.company)
        if submission_key is not None:
            previous = DocumentEmailLog.objects.filter(
                company=document.company, submission_key=submission_key
            ).first()
            if previous is not None:
                if any(getattr(previous, key) != value for key, value in payload.items()):
                    raise ValueError("This submission was already used. Reopen the email form before sending again.")
                return previous
        if document.status not in policy.email_statuses:
            raise ValueError("This document status does not allow email delivery.")
        attachment = DocumentAttachment.objects.filter(
            company=document.company, content_type=content_type, object_id=document.pk,
            document_type=policy.document_type,
        ).first()
        if not attachment:
            raise ValueError("The finalized PDF is unavailable. Contact your administrator.")
        try:
            with attachment.file.open("rb") as file_obj:
                pdf_bytes = file_obj.read()
        except (OSError, ValueError) as exc:
            raise ValueError("The finalized PDF could not be read.") from exc

        defaults = {**payload, "sent_by": actor, "attachment_name": attachment.original_filename}
        if submission_key is None:
            log = DocumentEmailLog.objects.create(company=document.company, **defaults)
        else:
            log, created = DocumentEmailLog.objects.get_or_create(
                company=document.company, submission_key=submission_key, defaults=defaults,
            )
            if not created:
                if any(getattr(log, key) != value for key, value in payload.items()):
                    raise ValueError("This submission was already used. Reopen the email form before sending again.")
                return log
        # Maintain the existing public attachment name across older snapshot paths.
        log.attachment_name = f"{document.document_number.replace('/', '-')}.pdf"
        log.save(update_fields=["attachment_name"])
        record_audit(
            company=document.company, actor=actor, event="DOCUMENT_EMAIL_PENDING", obj=document,
            description=f"Email submission recorded for {document.document_number}",
        )

    try:
        sender = CompanyEmailSender.objects.filter(company_id=document.company_id).first()
        message = EmailMessage(
            subject=subject, body=body, from_email=sender.sender_email if sender else settings.DEFAULT_FROM_EMAIL,
            to=[recipient], cc=[address.strip() for address in (cc or "").split(",") if address.strip()],
        )
        message.attach(log.attachment_name, pdf_bytes, "application/pdf")
        if sender:
            send_document_message(sender, message, log.attachment_name, pdf_bytes)
        elif message.send(fail_silently=False) != 1:
            raise RuntimeError("The email backend did not acknowledge submission.")
    except Exception as exc:
        logger.warning("Document email submission %s raised %s.", log.pk, type(exc).__name__)
        uncertain = isinstance(exc, (OSError, RequestException)) or isinstance(exc.__cause__, (OSError, RequestException))
        log.status = DocumentEmailLog.Status.UNCERTAIN if uncertain else DocumentEmailLog.Status.FAILED
        if uncertain:
            log.error_message = "Delivery is unconfirmed. Check the provider before sending again."
        elif isinstance(exc, MailSenderError):
            log.error_message = str(exc)
        else:
            log.error_message = f"Email submission failed ({type(exc).__name__}). Contact your administrator."
    else:
        log.status = DocumentEmailLog.Status.SENT
        log.sent_at = timezone.now()

    event = "DOCUMENT_EMAIL_SUBMITTED" if log.status == DocumentEmailLog.Status.SENT else f"DOCUMENT_EMAIL_{log.status}"
    with transaction.atomic():
        log.save(update_fields=["status", "error_message", "sent_at"])
        record_audit(
            company=document.company, actor=actor, event=event, obj=document,
            description=f"Email submission {log.pk} for {document.document_number} is {log.get_status_display().lower()}",
        )
    return log
