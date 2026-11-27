"""Provider contract tests use captured requests and never contact Microsoft."""
from unittest.mock import Mock, patch

from django.core.mail import EmailMessage
from django.test import SimpleTestCase, override_settings

from config.email_backend import GraphEmailBackend


@override_settings(
    MS_GRAPH_TENANT_ID="example-tenant",
    MS_GRAPH_CLIENT_ID="example-client",
    MS_GRAPH_CLIENT_SECRET="synthetic-graph-test-value",
    MS_GRAPH_SENDER_EMAIL="portal@example.test",
    DEFAULT_FROM_EMAIL="portal@example.test",
)
class GraphEmailContractTests(SimpleTestCase):
    @patch("config.email_backend.requests.post")
    @patch("config.email_backend._confidential_client")
    def test_pdf_submission_requires_provider_acceptance(self, client, post):
        client.return_value.acquire_token_for_client.return_value = {"access_token": "local-test-token"}
        post.return_value = Mock(status_code=202)
        message = EmailMessage("Invoice", "Attached", to=["customer@example.test"])
        message.attach("invoice.pdf", b"%PDF-test", "application/pdf")
        backend = GraphEmailBackend()
        self.assertEqual(backend.send_messages([message]), 1)
        self.assertEqual(post.call_args.kwargs["json"]["message"]["attachments"][0]["name"], "invoice.pdf")
        self.assertEqual(post.call_args.kwargs["json"]["message"]["toRecipients"][0]["emailAddress"]["address"], "customer@example.test")
        post.return_value.status_code = 429
        with self.assertRaisesMessage(RuntimeError, "HTTP 429"):
            backend.send_messages([message])
