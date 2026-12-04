from base64 import b64decode, urlsafe_b64decode
from email import message_from_bytes
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from django.core.mail import EmailMessage
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from clients.models import Client
from core.testing import join, login, make_company, make_user
from documents.emailing import send_financial_document_email
from documents.models import DocumentEmailLog
from documents.services import store_document_pdf
from invoices.models import Invoice

from .mail_sender import GMAIL_SEND_SCOPE, MailSenderError, save_sender, send_document_message
from .models import CompanyEmailSender, Membership


@override_settings(
    DOCUMENT_EMAIL_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    GOOGLE_MAIL_CLIENT_ID="portal-test-client",
    GOOGLE_MAIL_CLIENT_SECRET="synthetic-oauth-secret",
    GOOGLE_MAIL_REDIRECT_URI="https://portal.example.test/companies/settings/document-email/gmail/callback/",
)
class WorkspaceSenderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Sender workspace")
        cls.other_company = make_company("Another sender workspace")
        cls.admin = make_user("sender-admin")
        cls.admin_membership = join(cls.admin, cls.company, Membership.Role.ADMIN)
        cls.other_membership = join(cls.admin, cls.other_company, Membership.Role.ADMIN)
        cls.manager = make_user("sender-manager")
        cls.manager_membership = join(cls.manager, cls.company, Membership.Role.MANAGER)

    def test_company_admin_saves_encrypted_sender_without_exposing_the_key(self):
        url = reverse("company_document_email")
        settings = {"sender_email": "billing@example.test", "api_key": "re_synthetic_credential"}
        self.assertEqual(login(self.manager, self.manager_membership).post(url, settings).status_code, 403)
        admin = login(self.admin, self.admin_membership)
        self.assertRedirects(admin.post(url, settings), url)
        sender = CompanyEmailSender.objects.get(company=self.company)
        self.assertEqual(sender.sender_email, settings["sender_email"])
        self.assertNotIn(settings["api_key"], sender.encrypted_credential)
        self.assertNotContains(admin.get(url), settings["api_key"])
        other = login(self.admin, self.other_membership)
        self.assertNotContains(other.get(url), sender.sender_email)
        other.post(reverse("company_document_email_default"))
        sender.refresh_from_db()

    @patch("companies.mail_views.connect_gmail")
    def test_gmail_callback_is_bound_to_the_workspace_and_single_use(self, connect):
        connect.return_value = ("sender@gmail.com", "synthetic-refresh-token")
        http = login(self.admin, self.admin_membership)
        start = http.post(reverse("company_document_gmail_start"))
        query = parse_qs(urlsplit(start["Location"]).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertIn(GMAIL_SEND_SCOPE, query["scope"][0])
        landing = reverse("company_document_gmail_callback")
        response_params = {"state": query["state"][0], "code": "synthetic-authorisation-code"}
        session = http.session
        session["active_membership_id"] = self.other_membership.pk
        session.save()
        self.assertEqual(http.get(landing, response_params).status_code, 400)
        connect.assert_not_called()
        session = http.session
        session["active_membership_id"] = self.admin_membership.pk
        session.save()
        self.assertRedirects(http.get(landing, response_params), reverse("company_document_email"))
        self.assertEqual(CompanyEmailSender.objects.get(company=self.company).sender_email, "sender@gmail.com")
        self.assertEqual(http.get(landing, response_params).status_code, 400)
        self.assertFalse(CompanyEmailSender.objects.filter(company=self.other_company).exists())

    @patch("companies.mail_sender.requests.post")
    def test_gmail_send_refreshes_the_token_and_attaches_the_mime_pdf(self, post):
        sender = save_sender(self.company, CompanyEmailSender.Provider.GMAIL, "sender@gmail.com", "synthetic-refresh")
        pdf = b"%PDF-sample"
        message = EmailMessage("Invoice", "Please find it attached.", sender.sender_email,
                               ["buyer@example.test"], cc=["copy@example.test"])
        message.attach("invoice.pdf", pdf, "application/pdf")
        token = Mock(status_code=200)
        token.json.return_value = {"access_token": "synthetic-access"}
        receipt = Mock(status_code=200)
        receipt.json.return_value = {"id": "synthetic-receipt"}
        post.side_effect = [token, receipt]
        send_document_message(sender, message, "invoice.pdf", pdf)

        token_call, send_call = post.call_args_list
        self.assertEqual(token_call.kwargs["data"]["refresh_token"], "synthetic-refresh")
        self.assertEqual(send_call.kwargs["headers"]["Authorization"], "Bearer synthetic-access")
        delivered = message_from_bytes(urlsafe_b64decode(send_call.kwargs["json"]["raw"]))
        self.assertEqual(delivered["From"], sender.sender_email)
        self.assertEqual(delivered["Cc"], "copy@example.test")
        attachment = next(part for part in delivered.walk() if part.get_content_type() == "application/pdf")
        self.assertEqual(attachment.get_payload(decode=True), pdf)

    @patch("companies.mail_sender.requests.post")
    def test_invoice_email_uses_only_its_companies_configured_sender(self, post):
        sender = save_sender(self.company, CompanyEmailSender.Provider.RESEND,
                             "sales@example.test", "re_synthetic")
        save_sender(self.other_company, CompanyEmailSender.Provider.RESEND,
                    "other@example.test", "re_another_synthetic")
        buyer = Client.objects.create(company=self.company, name="Sample buyer")
        invoice = Invoice.objects.create(company=self.company, document_number="INV/SENDER/001",
                                         document_date=timezone.localdate(), status="ISSUED",
                                         client=buyer, created_by=self.admin)
        pdf = b"%PDF-sample"
        receipt = Mock(status_code=200)
        receipt.json.return_value = {"id": "synthetic-receipt"}
        post.return_value = receipt
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            store_document_pdf(invoice, self.admin, "INVOICE", pdf)
            sent = send_financial_document_email(invoice, "invoice", self.admin, "buyer@example.test",
                                                 "Invoice", "Please find it attached.", "copy@example.test")
        self.assertEqual(sent.status, DocumentEmailLog.Status.SENT)
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer re_synthetic")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["from"], sender.sender_email)
        self.assertEqual(payload["cc"], ["copy@example.test"])
        self.assertEqual(b64decode(payload["attachments"][0]["content"]), pdf)

        sender.sender_email = "altered@example.test"
        with self.assertRaises(MailSenderError):
            send_document_message(sender, EmailMessage(), "invoice.pdf", pdf)
        self.assertEqual(post.call_count, 1)
