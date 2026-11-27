from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Company, Membership

User = get_user_model()


class TenantFoundationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="admin@a.test", email="admin@a.test", password="Strong-pass-123"
        )
        self.other_user = User.objects.create_user(
            username="other@a.test", email="other@a.test", password="Strong-pass-123"
        )
        self.company = Company.objects.create(name="Alpha Ltd", status=Company.Status.ACTIVE)
        self.membership = Membership.objects.create(
            user=self.user, company=self.company, role=Membership.Role.ADMIN
        )

    def test_membership_unique_per_company(self):
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Membership.objects.create(
                    user=self.user, company=self.company, role=Membership.Role.STAFF
                )

    def test_company_selection_sets_session(self):
        self.client.login(username=self.user.username, password="Strong-pass-123")
        response = self.client.post(reverse("company_select"), {"membership": self.membership.pk})
        self.assertRedirects(response, reverse("dashboard"))
        self.assertEqual(self.client.session["active_membership_id"], self.membership.pk)

    def test_user_cannot_select_another_users_membership(self):
        self.client.login(username=self.other_user.username, password="Strong-pass-123")
        response = self.client.post(reverse("company_select"), {"membership": self.membership.pk})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("active_membership_id", self.client.session)

    def test_inactive_company_selection_is_removed_from_session(self):
        self.company.status = Company.Status.SUSPENDED
        self.company.save(update_fields=["status"])
        self.client.login(username=self.user.username, password="Strong-pass-123")
        session = self.client.session
        session["active_membership_id"] = self.membership.pk
        session.save()
        self.client.get(reverse("dashboard"))
        self.assertNotIn("active_membership_id", self.client.session)

    def test_non_platform_user_cannot_open_company_administration(self):
        self.client.login(username=self.user.username, password="Strong-pass-123")
        response = self.client.get(reverse("company_admin_list"))
        self.assertEqual(response.status_code, 403)

    def test_company_activation_rejects_get_requests(self):
        platform_admin = User.objects.create_superuser(
            username="platform", email="platform@example.com", password="Strong-pass-123"
        )
        self.client.login(username=platform_admin.username, password="Strong-pass-123")
        response = self.client.get(reverse("company_activate", args=[self.company.pk]))
        self.assertEqual(response.status_code, 405)

    def test_revoked_membership_selection_is_removed_from_session(self):
        self.client.login(username=self.user.username, password="Strong-pass-123")
        session = self.client.session
        session["active_membership_id"] = self.membership.pk
        session.save()
        self.membership.is_active = False
        self.membership.save(update_fields=["is_active"])
        self.client.get(reverse("dashboard"))
        self.assertNotIn("active_membership_id", self.client.session)


class CompanySettingsTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Settings Ltd", status=Company.Status.ACTIVE, state_code="29")
        self.admin = User.objects.create_user(username="settings-admin", email="settings-admin@example.com", password="Strong-pass-123")
        self.staff = User.objects.create_user(username="settings-staff", email="settings-staff@example.com", password="Strong-pass-123")
        self.admin_membership = Membership.objects.create(user=self.admin, company=self.company, role=Membership.Role.ADMIN)
        self.staff_membership = Membership.objects.create(user=self.staff, company=self.company, role=Membership.Role.STAFF)

    def activate(self, user, membership):
        self.client.login(username=user.username, password="Strong-pass-123")
        session = self.client.session
        session["active_membership_id"] = membership.pk
        session.save()

    def test_admin_can_open_company_settings(self):
        self.activate(self.admin, self.admin_membership)
        response = self.client.get(reverse("company_settings"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Document numbering")

    def test_staff_cannot_change_company_settings(self):
        self.activate(self.staff, self.staff_membership)
        self.assertEqual(self.client.get(reverse("company_settings")).status_code, 403)

    def test_settings_are_created_only_for_the_active_company(self):
        from .models import CompanyDocumentSettings
        self.activate(self.admin, self.admin_membership)
        self.client.get(reverse("company_settings"))
        self.assertTrue(CompanyDocumentSettings.objects.filter(company=self.company).exists())
        self.assertEqual(CompanyDocumentSettings.objects.count(), 1)

    def test_duplicate_document_prefixes_are_rejected(self):
        from django.core.exceptions import ValidationError
        from .models import CompanyDocumentSettings
        settings_obj = CompanyDocumentSettings(
            company=self.company, quotation_prefix="SAME", purchase_order_prefix="SAME", invoice_prefix="INV"
        )
        with self.assertRaises(ValidationError):
            settings_obj.full_clean()

    def test_configured_prefix_and_padding_apply_to_new_numbers(self):
        from datetime import date
        from .models import CompanyDocumentSettings
        from documents.services import next_document_number
        CompanyDocumentSettings.objects.create(company=self.company, quotation_prefix="OFR", number_padding=4)
        self.assertEqual(next_document_number(self.company, "QUOTATION", date(2026, 5, 1)), "OFR/2026-27/0001")
        settings_obj = CompanyDocumentSettings.objects.get(company=self.company)
        settings_obj.quotation_prefix = "NEW"
        settings_obj.save()
        self.assertEqual(next_document_number(self.company, "QUOTATION", date(2026, 5, 1)), "NEW/2026-27/0002")

class CompanyProfileValidationTests(TestCase):
    def test_company_gstin_structure_and_state_code_are_validated(self):
        from .forms import CompanyProfileForm
        from .constants import is_valid_gstin

        self.assertTrue(is_valid_gstin("29ABCDE1234F1Z5"))
        self.assertFalse(is_valid_gstin("29ABCDE1234F1"))
        company = Company.objects.create(name="GST Validation Ltd", state_code="29")
        form = CompanyProfileForm({
            "name": company.name, "legal_name": "", "email": "", "phone": "",
            "gstin": "27ABCDE1234F1Z5", "state_code": "29", "address": "",
        }, instance=company)
        self.assertFalse(form.is_valid())
        self.assertIn("gstin", form.errors)

    def test_password_validators_are_enabled(self):
        from django.conf import settings
        names = {entry["NAME"].rsplit(".", 1)[-1] for entry in settings.AUTH_PASSWORD_VALIDATORS}
        self.assertIn("MinimumLengthValidator", names)
        self.assertIn("CommonPasswordValidator", names)


class CompanyProvisioningTests(TestCase):
    def test_new_company_admin_receives_password_setup_email(self):
        from django.core import mail
        from django.test import override_settings
        mail.outbox = []
        platform_admin = User.objects.create_superuser(
            username="provision-platform", email="provision-platform@example.com", password="Strong-pass-123"
        )
        self.client.login(username=platform_admin.username, password="Strong-pass-123")
        payload = {
            "name": "Provisioned Workspace", "legal_name": "", "email": "", "phone": "",
            "gstin": "", "state_code": "", "address": "",
            "admin_email": "new-admin@example.com", "admin_full_name": "New Company Admin",
        }
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(reverse("company_create"), payload)
        self.assertEqual(response.status_code, 302)
        new_admin = User.objects.get(email="new-admin@example.com")
        self.assertTrue(new_admin.is_active)
        self.assertTrue(new_admin.has_usable_password())
        self.assertTrue(Membership.objects.filter(user=new_admin, company__name="Provisioned Workspace", role=Membership.Role.ADMIN).exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/accounts/reset/", mail.outbox[0].body)

    def test_activation_sends_password_setup_for_existing_unusable_admin(self):
        from django.core import mail
        from django.test import override_settings
        mail.outbox = []
        company = Company.objects.create(name="Legacy Admin Workspace", status=Company.Status.PENDING)
        admin = User.objects.create_user(
            username="legacy-admin", email="legacy-admin@example.com", is_active=False
        )
        admin.set_unusable_password()
        admin.save(update_fields=["password"])
        Membership.objects.create(user=admin, company=company, role=Membership.Role.ADMIN)
        platform_admin = User.objects.create_superuser(
            username="activate-platform", email="activate-platform@example.com", password="Strong-pass-123"
        )
        self.client.login(username=platform_admin.username, password="Strong-pass-123")
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(reverse("company_activate", args=[company.pk]))
        self.assertEqual(response.status_code, 302)
        admin.refresh_from_db()
        self.assertTrue(admin.is_active)
        self.assertTrue(admin.has_usable_password())
        self.assertEqual(len(mail.outbox), 1)

    def test_activation_does_not_enable_admin_with_revoked_membership(self):
        company = Company.objects.create(name="Revoked Admin Workspace", status=Company.Status.PENDING)
        admin = User.objects.create_user(
            username="revoked-admin", email="revoked-admin@example.com", password="Strong-pass-123", is_active=False
        )
        Membership.objects.create(user=admin, company=company, role=Membership.Role.ADMIN, is_active=False)
        platform_admin = User.objects.create_superuser(
            username="revoked-platform", email="revoked-platform@example.com", password="Strong-pass-123"
        )
        self.client.login(username=platform_admin.username, password="Strong-pass-123")
        response = self.client.post(reverse("company_activate", args=[company.pk]))
        self.assertEqual(response.status_code, 302)
        admin.refresh_from_db()
        self.assertFalse(admin.is_active)


class CompanyTeamAdministrationTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Team Workspace", status=Company.Status.ACTIVE)
        self.admin = User.objects.create_user(username="team-admin", email="team-admin@example.com", password="Strong-pass-123")
        self.membership = Membership.objects.create(user=self.admin, company=self.company, role=Membership.Role.ADMIN)
        self.client.login(username=self.admin.username, password="Strong-pass-123")
        session = self.client.session
        session["active_membership_id"] = self.membership.pk
        session.save()

    def test_admin_can_open_team_and_audit_pages(self):
        self.assertEqual(self.client.get(reverse("company_team")).status_code, 200)
        self.assertEqual(self.client.get(reverse("company_audit_log")).status_code, 200)

    def test_admin_can_add_new_staff_member(self):
        from django.core import mail
        from django.test import override_settings
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(reverse("company_team_invite"), {
                    "email": "new-staff@example.com", "full_name": "New Staff", "role": Membership.Role.STAFF,
                })
        self.assertEqual(response.status_code, 302)
        new_user = User.objects.get(email="new-staff@example.com")
        self.assertTrue(Membership.objects.filter(user=new_user, company=self.company, role=Membership.Role.STAFF, is_active=True).exists())
        self.assertEqual(len(mail.outbox), 1)
        from documents.models import AuditEvent
        self.assertTrue(AuditEvent.objects.filter(company=self.company, event="MEMBER_INVITED").exists())

    def test_last_active_admin_cannot_be_revoked(self):
        response = self.client.post(reverse("company_team_revoke", args=[self.membership.pk]))
        self.assertEqual(response.status_code, 302)
        self.membership.refresh_from_db()
        self.assertTrue(self.membership.is_active)

    def test_staff_cannot_access_team_administration(self):
        staff = User.objects.create_user(username="team-staff", email="team-staff@example.com", password="Strong-pass-123")
        membership = Membership.objects.create(user=staff, company=self.company, role=Membership.Role.STAFF)
        self.client.logout()
        self.client.login(username=staff.username, password="Strong-pass-123")
        session = self.client.session
        session["active_membership_id"] = membership.pk
        session.save()
        self.assertEqual(self.client.get(reverse("company_team")).status_code, 403)
