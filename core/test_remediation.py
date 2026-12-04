from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client as HttpClient, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from clients.models import Client
from companies.models import Membership
from documents.models import AuditEvent, DocumentAttachment, DocumentEmailLog
from documents.test_regressions import ROW, _items
from enquiries.models import Enquiry
from invoices.models import Invoice
from quotations.models import Quotation
from core.testing import join, login, make_company, make_user


class ControlledRemediationTests(TestCase):
    def setUp(self):
        self.company = make_company("Local Company")
        self.user = make_user("workspace_admin")
        self.member = join(self.user, self.company, Membership.Role.ADMIN)
        self.http = login(self.user, self.member)
        self.party = Client.objects.create(company=self.company, name="Local Customer")
        self.today = timezone.localdate()
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.media = Path(storage.name)
        settings = override_settings(MEDIA_ROOT=self.media)
        settings.enable()
        self.addCleanup(settings.disable)

    def _invoice_data(self, **line):
        return {
            "client": self.party.pk, "document_date": self.today.isoformat(),
            "place_of_supply_state_code": self.company.state_code,
            **_items([{**ROW, **line}]),
        }

    def _draft(self):
        response = self.http.post(reverse("invoice_create"), self._invoice_data())
        self.assertEqual(response.status_code, 302)
        return Invoice.objects.get(company=self.company)

    def test_suspend_and_reactivate_audit_and_invalidate_workspace(self):
        url = reverse("company_suspend", args=[self.company.pk])
        self.assertEqual(self.http.post(url).status_code, 403)
        platform = HttpClient()
        platform.force_login(get_user_model().objects.create_superuser("platform", "platform@example.test", "Example-Password-453!"))
        self.assertEqual(platform.get(url).status_code, 405)
        self.assertEqual(platform.post(url).status_code, 302)
        self.assertNotEqual(self.http.get(reverse("dashboard")).status_code, 200)
        self.assertEqual(platform.post(reverse("company_activate", args=[self.company.pk])).status_code, 302)
        self.assertEqual(login(self.user, self.member).get(reverse("dashboard")).status_code, 200)
        self.assertCountEqual(
            AuditEvent.objects.filter(company=self.company).values_list("event", flat=True),
            ["COMPANY_SUSPENDED", "COMPANY_REACTIVATED"],
        )

    def test_django_admin_rejects_tenant_staff_even_with_staff_flag(self):
        staff = make_user("admin_staff", is_staff=True)
        http = HttpClient()
        http.force_login(staff)
        self.assertRedirects(http.get(reverse("admin:index")), "/django-admin/login/?next=/django-admin/")

    def test_disabled_admin_does_not_satisfy_last_admin_guard(self):
        disabled = make_user("disabled", is_active=False)
        join(disabled, self.company, Membership.Role.ADMIN)
        self.http.post(reverse("company_team_revoke", args=[self.member.pk]))
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)

    def test_peer_enquiry_not_in_staff_form_and_cannot_be_selected(self):
        staff = make_user("quote_staff")
        http = login(staff, join(staff, self.company, Membership.Role.STAFF))
        enquiry = Enquiry.objects.create(
            title="Restricted peer enquiry", company=self.company, client=self.party,
            created_by=self.user, enquiry_number="ENQ-PRIVATE",
        )
        url = reverse("quotation_create")
        self.assertNotContains(http.get(url), enquiry.title)
        response = http.post(url, {**self._invoice_data(), "subject": "Proposal", "enquiry": enquiry.pk})
        self.assertEqual(response.status_code, 200)
        self.assertIn("enquiry", response.context["form"].errors)
        self.assertFalse(Quotation.objects.exists())

    def test_payment_pdf_download_uses_the_authorized_view(self):
        invoice = self._draft()
        self.http.post(reverse("document_finalize", args=["invoice", invoice.pk]))
        attachment = DocumentAttachment.objects.get(object_id=invoice.pk, document_type="INVOICE")
        path = settings_media_url(attachment.file.name)
        self.assertEqual(self.http.get(path).status_code, 404)
        url = reverse("document_download", args=["invoice", invoice.pk])
        self.assertEqual(HttpClient().post(url).status_code, 302)
        pdf = self.http.post(url)
        self.assertTrue(b"".join(pdf.streaming_content).startswith(b"%PDF"))
        other = make_company("Other Company")
        other_user = make_user("other_download")
        other_http = login(other_user, join(other_user, other, Membership.Role.ADMIN))
        self.assertEqual(other_http.post(url).status_code, 404)

    def test_mail_replay_does_not_resubmit(self):
        invoice = self._draft()
        self.http.post(reverse("document_finalize", args=["invoice", invoice.pk]))
        url = reverse("document_email", args=["invoice", invoice.pk])
        submission = self.http.get(url)
        self.assertContains(submission, 'name="submission_key"')
        payload = {"submission_key": uuid4(), "recipient": "customer@example.test", "subject": "Invoice", "body": "Attached"}
        self.assertEqual(self.http.post(url, payload).status_code, 302)
        self.assertEqual(self.http.post(url, payload).status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(DocumentEmailLog.objects.get().status, "SENT")

    def test_stale_revision_cannot_overwrite_draft(self):
        draft = self._draft()
        stale = draft.updated_at.isoformat()
        item = draft.items.get()
        data = self._invoice_data()
        data.update(_items([{**ROW, "id": item.pk, "invoice": draft.pk}], initial=1))
        url = reverse("invoice_edit", args=[draft.pk])
        self.assertEqual(self.http.post(url, {**data, "revision": stale, "notes": "first"}).status_code, 302)
        self.assertEqual(self.http.post(url, {**data, "revision": stale, "notes": "second"}).status_code, 409)
        draft.refresh_from_db()
        self.assertEqual(draft.notes, "first")

    def test_overflow_rolls_back_invoice_and_number(self):
        response = self.http.post(reverse("invoice_create"), self._invoice_data(quantity="100000000.000", unit_price="10000.00"))
        self.assertContains(response, "exceeds the supported amount")
        self.assertFalse(Invoice.objects.exists())
        self.assertTrue(self._draft().document_number.endswith("/000001"))

    def test_accepted_quotation_provenance_cannot_be_manually_attached(self):
        quote = Quotation.objects.create(
            company=self.company, client=self.party, created_by=self.user, document_number="QT/1",
            document_date=self.today, subject="Proposal", status=Quotation.Status.ACCEPTED,
        )
        data = {**self._invoice_data(), "quotation": quote.pk}
        self.assertEqual(self.http.post(reverse("invoice_create"), data).status_code, 302)
        self.assertIsNone(Invoice.objects.get().quotation_id)

    def test_late_quotation_cannot_be_accepted(self):
        quote = Quotation.objects.create(
            company=self.company, client=self.party, created_by=self.user, document_number="QT/LATE",
            document_date=self.today - timedelta(days=3), valid_until=self.today - timedelta(days=1),
            subject="Proposal", status=Quotation.Status.ISSUED,
        )
        response = self.http.post(reverse("quotation_set_status", args=[quote.pk, "ACCEPTED"]), follow=True)
        self.assertContains(response, "has expired")
        quote.refresh_from_db()
        self.assertEqual(quote.status, Quotation.Status.ISSUED)

    def test_cancelled_csv_invoice_has_no_outstanding_balance(self):
        invoice = self._draft()
        Invoice.objects.filter(pk=invoice.pk).update(status=Invoice.Status.CANCELLED, grand_total=Decimal("100.00"))
        url = reverse("invoice_report_csv")
        response = self.http.get(url, {"start_date": self.today, "end_date": self.today})
        self.assertIn(b"Cancelled,Cancelled,100.00,0.00,0.00", b"".join(response.streaming_content))
        self.assertEqual(self.http.get(url, {"start_date": self.today + timedelta(days=1)}).status_code, 400)

    def test_delete_audit_retains_record_id(self):
        pk = self.party.pk
        self.assertEqual(self.http.post(reverse("client_delete", args=[pk])).status_code, 302)
        self.assertEqual(AuditEvent.objects.get(event="CLIENT_DELETED").object_id, str(pk))

    def test_pdf_storage_is_cleaned_up_when_audit_rolls_back(self):
        invoice = self._draft()
        self.http.raise_request_exception = False
        with patch("documents.services.record_audit", side_effect=RuntimeError("Synthetic audit failure")):
            response = self.http.post(reverse("document_finalize", args=["invoice", invoice.pk]))
        self.assertEqual(response.status_code, 500)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.DRAFT)
        self.assertFalse(DocumentAttachment.objects.exists())
        self.assertEqual(list(self.media.rglob("*.pdf")), [])

    def test_logo_is_normalized_and_workspace_scoped(self):
        from companies.forms import CompanyProfileForm
        data = BytesIO()
        Image.new("RGB", (10, 10), "blue").save(data, format="JPEG")
        form = CompanyProfileForm(
            {"name": self.company.name, "state_code": "29"},
            {"logo": SimpleUploadedFile("original.jpg", data.getvalue(), "image/jpeg")},
            instance=self.company,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertContains(self.http.get(reverse("company_settings")), reverse("company_logo"))
        logo = self.http.get(reverse("company_logo"))
        self.assertTrue(b"".join(logo.streaming_content).startswith(b"\x89PNG"))
        self.assertEqual(HttpClient().get(reverse("company_logo")).status_code, 302)
        workspace_logo = reverse("company_workspace_logo", args=[self.company.pk])
        dashboard = self.http.get(reverse("dashboard"))
        self.assertContains(dashboard, workspace_logo)
        self.assertContains(dashboard, "Business Management Portal is Powered By TechNext")
        logo = self.http.get(workspace_logo)
        self.assertEqual(logo["Content-Type"], "image/png")
        self.assertTrue(b"".join(logo.streaming_content).startswith(b"\x89PNG"))
        self.assertEqual(self.http.get(reverse("company_workspace_logo", args=[self.company.pk + 1])).status_code, 404)
        self.assertEqual(HttpClient().get(workspace_logo).status_code, 302)


def settings_media_url(name):
    return f"/media/{name}"


class PasswordResetAddressTests(TestCase):
    def test_peer_addresses_do_not_share_a_bucket(self):
        cache.clear()
        self.addCleanup(cache.clear)
        url = reverse("password_reset")
        client = HttpClient()
        for _ in range(3):
            self.assertEqual(client.post(url, {"email": "example@example.test"}, REMOTE_ADDR="192.0.2.1").status_code, 302)
        self.assertEqual(client.post(url, {"email": "example@example.test"}, REMOTE_ADDR="192.0.2.1").status_code, 200)
        self.assertEqual(client.post(url, {"email": "example@example.test"}, REMOTE_ADDR="192.0.2.2").status_code, 302)


class SharedThrottleTests(TestCase):
    def test_missing_password_cannot_clear_the_login_budget(self):
        cache.clear()
        self.addCleanup(cache.clear)
        user = make_user("locked_signin")
        http = HttpClient()
        url = reverse("login")
        for _ in range(5):
            http.post(url, {"username": user.username, "password": "invalid"})
        http.post(url, {"username": user.username, "password": ""})
        response = http.post(url, {"username": user.username, "password": "Strong-pass-123!xyz"})
        self.assertContains(response, "Too many unsuccessful sign-in attempts")

    def test_redis_admission_is_atomic(self):
        from concurrent.futures import ThreadPoolExecutor
        from django.conf import settings
        from accounts.rate_limit import reserve_attempt

        if settings.CACHES["default"]["BACKEND"] != "django_redis.cache.RedisCache":
            self.skipTest("Requires the Redis cache backend.")
        key = f"test:shared-admission:{uuid4()}"
        self.addCleanup(cache.delete, key)
        with ThreadPoolExecutor(max_workers=8) as workers:
            def submit(_):
                return reserve_attempt((key, 5, 10))

            self.assertEqual(sum(workers.map(submit, range(24))), 5)

    def test_reset_token_expiry_at_configured_boundary(self):
        from datetime import datetime
        from django.conf import settings
        from django.contrib.auth.tokens import PasswordResetTokenGenerator

        user = make_user("reset_expiry")
        generator = PasswordResetTokenGenerator()
        now = datetime(2026, 1, 1)
        with patch.object(generator, "_now", return_value=now):
            token = generator.make_token(user)
        with patch.object(generator, "_now", return_value=now + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT)):
            self.assertTrue(generator.check_token(user, token))
        with patch.object(generator, "_now", return_value=now + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT + 1)):
            self.assertFalse(generator.check_token(user, token))
