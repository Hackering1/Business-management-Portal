from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from companies.models import Company, Membership

User = get_user_model()


class DashboardTests(TestCase):
    def test_anonymous_user_redirected_to_login(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_dashboard_requires_active_company(self):
        user = User.objects.create_user(
            username="staff", email="staff@example.com", password="Strong-pass-123"
        )
        self.client.login(username="staff", password="Strong-pass-123")
        response = self.client.get(reverse("dashboard"))
        self.assertRedirects(response, reverse("company_select"))

    def test_platform_admin_is_redirected_to_company_administration(self):
        admin = User.objects.create_superuser(
            username="platform", email="platform@example.com", password="Strong-pass-123"
        )
        self.client.login(username=admin.username, password="Strong-pass-123")
        response = self.client.get(reverse("dashboard"))
        self.assertRedirects(response, reverse("company_admin_list"))


class MicrosoftGraphEmailBackendTests(TestCase):
    def test_graph_backend_posts_email_and_attachment_and_counts_accepted_submission(self):
        import base64
        from unittest.mock import Mock, patch
        from django.core.mail import EmailMessage
        from django.test import override_settings
        from config.email_backend import GraphEmailBackend

        message = EmailMessage(
            subject="Invoice ready", body="Please see attached.",
            from_email="hr@technnext.com", to=["customer@example.com"],
            cc=["copy@example.com"],
        )
        message.attach("invoice.pdf", b"%PDF-test", "application/pdf")
        token_client = Mock()
        token_client.acquire_token_for_client.return_value = {"access_token": "test-token"}
        response = Mock(status_code=202)
        with override_settings(
            MS_GRAPH_TENANT_ID="tenant", MS_GRAPH_CLIENT_ID="client",
            MS_GRAPH_CLIENT_SECRET="secret", MS_GRAPH_SENDER_EMAIL="hr@technnext.com",
            MS_GRAPH_SCOPE="https://graph.microsoft.com/.default", DEFAULT_FROM_EMAIL="hr@technnext.com",
        ), patch("config.email_backend._confidential_client", return_value=token_client), patch(
            "config.email_backend.requests.post", return_value=response
        ) as post:
            sent = GraphEmailBackend().send_messages([message])

        self.assertEqual(sent, 1)
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://graph.microsoft.com/v1.0/users/hr@technnext.com/sendMail")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-token")
        graph_message = kwargs["json"]["message"]
        self.assertEqual(graph_message["toRecipients"][0]["emailAddress"]["address"], "customer@example.com")
        self.assertEqual(graph_message["ccRecipients"][0]["emailAddress"]["address"], "copy@example.com")
        self.assertEqual(base64.b64decode(graph_message["attachments"][0]["contentBytes"]), b"%PDF-test")

    def test_graph_backend_rejects_sender_mismatch(self):
        from django.core.mail import EmailMessage
        from django.test import override_settings
        from config.email_backend import GraphEmailBackend

        message = EmailMessage("Subject", "Body", "other@technnext.com", ["customer@example.com"])
        with override_settings(
            MS_GRAPH_TENANT_ID="tenant", MS_GRAPH_CLIENT_ID="client",
            MS_GRAPH_CLIENT_SECRET="secret", MS_GRAPH_SENDER_EMAIL="hr@technnext.com",
            MS_GRAPH_SCOPE="https://graph.microsoft.com/.default", DEFAULT_FROM_EMAIL="hr@technnext.com",
        ), self.assertRaisesMessage(ValueError, "DEFAULT_FROM_EMAIL must match"):
            GraphEmailBackend()._message_payload(message, "hr@technnext.com")

    def test_graph_backend_requires_http_202_acceptance(self):
        from unittest.mock import Mock, patch
        from django.core.mail import EmailMessage
        from django.test import override_settings
        from config.email_backend import GraphEmailBackend

        message = EmailMessage("Subject", "Body", "hr@technnext.com", ["customer@example.com"])
        token_client = Mock()
        token_client.acquire_token_for_client.return_value = {"access_token": "test-token"}
        with override_settings(
            MS_GRAPH_TENANT_ID="tenant", MS_GRAPH_CLIENT_ID="client",
            MS_GRAPH_CLIENT_SECRET="secret", MS_GRAPH_SENDER_EMAIL="hr@technnext.com",
            MS_GRAPH_SCOPE="https://graph.microsoft.com/.default", DEFAULT_FROM_EMAIL="hr@technnext.com",
        ), patch("config.email_backend._confidential_client", return_value=token_client), patch(
            "config.email_backend.requests.post", return_value=Mock(status_code=403)
        ), self.assertRaisesMessage(RuntimeError, "HTTP 403"):
            GraphEmailBackend().send_messages([message])
