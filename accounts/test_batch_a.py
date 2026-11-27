"""Regression tests for audit fixes F-11 (throttle strength), F-12 (reset ceilings), F-16 (email identity)."""
from unittest import mock
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client as HttpClient, TestCase
from django.urls import reverse
from accounts.models import User
from core.testing import PASSWORD, make_user


class LoginBudgetTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user("alice", "alice@example.com")

    def tearDown(self):
        cache.clear()

    def test_username_email_and_case_variants_share_one_budget(self):
        c = HttpClient()
        for identifier in ("alice", "alice@example.com", "ALICE@EXAMPLE.COM", "alice", "Alice@Example.com"):
            c.post(reverse("login"), {"username": identifier, "password": "wrong"})
        # Five failures using mixed identifiers exhaust the single per-account budget.
        for identifier in ("alice", "alice@example.com"):
            r = c.post(reverse("login"), {"username": identifier, "password": PASSWORD})
            self.assertContains(r, "Too many unsuccessful sign-in attempts")
            self.assertNotIn("_auth_user_id", c.session)

    def test_one_address_cannot_spray_many_accounts(self):
        c = HttpClient()
        for i in range(20):
            c.post(reverse("login"), {"username": f"nobody{i}@example.com", "password": "wrong"})
        r = c.post(reverse("login"), {"username": "alice", "password": PASSWORD})
        self.assertContains(r, "Too many unsuccessful sign-in attempts")
        other = HttpClient()
        other.post(reverse("login"), {"username": "alice", "password": PASSWORD}, REMOTE_ADDR="203.0.113.44")
        self.assertIn("_auth_user_id", other.session)

    def test_successful_login_clears_account_counter(self):
        c = HttpClient()
        for _ in range(4):
            c.post(reverse("login"), {"username": "alice", "password": "wrong"})
        c.post(reverse("login"), {"username": "alice", "password": PASSWORD})
        self.assertIn("_auth_user_id", c.session)
        c.post(reverse("logout"))
        for _ in range(4):
            c.post(reverse("login"), {"username": "alice", "password": "wrong"})
        r = c.post(reverse("login"), {"username": "alice", "password": PASSWORD})
        self.assertEqual(r.status_code, 302)


class ResetCeilingTests(TestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_one_address_cannot_mail_bomb_many_mailboxes(self):
        c = HttpClient()
        for i in range(10):
            make_user(f"u{i}", f"target{i}@example.com")
            self.assertEqual(c.post(reverse("password_reset"), {"email": f"target{i}@example.com"}).status_code, 302)
        self.assertEqual(len(mail.outbox), 10)
        make_user("u11", "target11@example.com")
        r = c.post(reverse("password_reset"), {"email": "target11@example.com"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Too many password-reset requests")
        self.assertEqual(len(mail.outbox), 10)

    def test_platform_wide_hourly_ceiling(self):
        make_user("g1", "g1@example.com"); make_user("g2", "g2@example.com"); make_user("g3", "g3@example.com")
        with mock.patch("accounts.forms.RESET_GLOBAL_LIMIT", 2):
            ok = [HttpClient().post(reverse("password_reset"), {"email": f"g{i}@example.com"},
                                    REMOTE_ADDR=f"198.51.100.{i}").status_code for i in (1, 2, 3)]
        self.assertEqual(ok, [302, 302, 200])


class EmailIdentityTests(TestCase):
    def test_email_is_stored_lowercase(self):
        u = User.objects.create_user("mixed", "Mixed.Case@Example.COM", PASSWORD)
        u.refresh_from_db()
        self.assertEqual(u.email, "mixed.case@example.com")

    def test_case_variant_duplicate_rejected_by_database(self):
        User.objects.create_user("first", "dup@example.com", PASSWORD)
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user("second", "DUP@example.com", PASSWORD)

    def test_case_variant_duplicate_rejected_by_model_validation(self):
        User.objects.create_user("first", "dup@example.com", PASSWORD)
        candidate = User(username="second", email="Dup@Example.com")
        with self.assertRaises(ValidationError):
            candidate.validate_unique()

    def test_legacy_mixed_case_login_by_email_still_resolves(self):
        make_user("legacy", "Legacy@Example.com")
        c = HttpClient()
        c.post(reverse("login"), {"username": "LEGACY@example.com", "password": PASSWORD})
        self.assertIn("_auth_user_id", c.session)
