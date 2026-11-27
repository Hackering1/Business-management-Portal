"""Regression tests for the Phase 6 audit fixes: F-02, F-05, F-06, F-10 (+ audit IP)."""
from django.core import mail
from django.core.cache import cache
from django.test import Client as HttpClient, RequestFactory, TestCase, override_settings
from django.urls import reverse
from accounts.models import User
from accounts.network import client_ip

PW = "Strong-pass-123!xyz"


class ClientIpTests(TestCase):
    rf = RequestFactory()

    def test_untrusted_by_default_forged_header_ignored(self):
        req = self.rf.get("/", REMOTE_ADDR="198.51.100.9", HTTP_X_FORWARDED_FOR="6.6.6.6")
        self.assertEqual(client_ip(req), "198.51.100.9")

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_one_trusted_proxy_uses_rightmost_entry_not_forged_leftmost(self):
        req = self.rf.get("/", REMOTE_ADDR="172.18.0.2", HTTP_X_FORWARDED_FOR="6.6.6.6, 203.0.113.7")
        self.assertEqual(client_ip(req), "203.0.113.7")

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_missing_or_invalid_header_falls_back_to_remote_addr(self):
        self.assertEqual(client_ip(self.rf.get("/", REMOTE_ADDR="172.18.0.2")), "172.18.0.2")
        self.assertEqual(client_ip(self.rf.get("/", REMOTE_ADDR="172.18.0.2", HTTP_X_FORWARDED_FOR="not-an-ip")), "172.18.0.2")

    @override_settings(TRUSTED_PROXY_COUNT=2)
    def test_two_trusted_proxies(self):
        req = self.rf.get("/", REMOTE_ADDR="10.0.0.3", HTTP_X_FORWARDED_FOR="1.1.1.1, 203.0.113.7, 10.0.0.2")
        self.assertEqual(client_ip(req), "203.0.113.7")


class LoginThrottleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("victim", "victim@example.com", PW)

    def tearDown(self):
        cache.clear()

    def _fail(self, n, **extra):
        c = HttpClient()
        for _ in range(n):
            c.post(reverse("login"), {"username": "victim@example.com", "password": "wrong"}, **extra)

    def test_throttle_message_is_shown_and_correct_password_blocked(self):
        self._fail(5)
        c = HttpClient()
        r = c.post(reverse("login"), {"username": "victim@example.com", "password": PW})
        self.assertContains(r, "Too many unsuccessful sign-in attempts")
        self.assertNotContains(r, "Invalid username/email or password")
        self.assertNotIn("_auth_user_id", c.session)

    def test_ordinary_failure_shows_generic_message_only(self):
        r = HttpClient().post(reverse("login"), {"username": "victim@example.com", "password": "wrong"})
        self.assertContains(r, "Invalid username/email or password")
        self.assertNotContains(r, "Too many")

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_attacker_behind_proxy_cannot_lock_out_victim_on_other_address(self):
        # Every request reaches Django from the proxy address; only X-Forwarded-For differs.
        self._fail(5, REMOTE_ADDR="172.18.0.2", HTTP_X_FORWARDED_FOR="198.51.100.66")
        victim = HttpClient()
        victim.post(reverse("login"), {"username": "victim@example.com", "password": PW},
                    REMOTE_ADDR="172.18.0.2", HTTP_X_FORWARDED_FOR="203.0.113.7")
        self.assertIn("_auth_user_id", victim.session)

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_forged_leftmost_forwarded_for_does_not_evade_throttle(self):
        c = HttpClient()
        for i in range(5):
            c.post(reverse("login"), {"username": "victim@example.com", "password": "wrong"},
                   REMOTE_ADDR="172.18.0.2", HTTP_X_FORWARDED_FOR=f"9.9.9.{i}, 198.51.100.66")
        r = c.post(reverse("login"), {"username": "victim@example.com", "password": PW},
                   REMOTE_ADDR="172.18.0.2", HTTP_X_FORWARDED_FOR="9.9.9.99, 198.51.100.66")
        self.assertContains(r, "Too many unsuccessful sign-in attempts")


class AdminLoginThrottleTests(TestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_superuser("root1", "root1@example.com", PW)

    def tearDown(self):
        cache.clear()

    def test_admin_login_is_throttled(self):
        c = HttpClient()
        url = "/django-admin/login/?next=/django-admin/"
        for _ in range(5):
            c.post(url, {"username": "root1", "password": "wrong", "next": "/django-admin/"})
        r = c.post(url, {"username": "root1", "password": PW, "next": "/django-admin/"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Too many unsuccessful sign-in attempts")
        self.assertNotIn("_auth_user_id", c.session)

    def test_admin_login_still_works_when_not_throttled(self):
        c = HttpClient()
        r = c.post("/django-admin/login/?next=/django-admin/", {"username": "root1", "password": PW, "next": "/django-admin/"})
        self.assertEqual(r.status_code, 302)
        self.assertIn("_auth_user_id", c.session)


class PasswordResetTests(TestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_user("rs", "reset-me@example.com", PW)

    def tearDown(self):
        cache.clear()

    def test_reset_request_succeeds_and_sends_email(self):
        r = HttpClient().post(reverse("password_reset"), {"email": "reset-me@example.com"})
        self.assertRedirects(r, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)

    def test_unknown_email_gets_same_response_and_no_mail(self):
        r = HttpClient().post(reverse("password_reset"), {"email": "nobody@example.com"})
        self.assertRedirects(r, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_fourth_request_in_window_is_throttled(self):
        c = HttpClient()
        for _ in range(3):
            self.assertEqual(c.post(reverse("password_reset"), {"email": "reset-me@example.com"}).status_code, 302)
        r = c.post(reverse("password_reset"), {"email": "reset-me@example.com"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Too many password-reset requests")
        self.assertEqual(len(mail.outbox), 3)

    def test_token_is_single_use(self):
        from django.contrib.auth.tokens import default_token_generator as g
        u = User.objects.get(username="rs")
        token = g.make_token(u)
        self.assertTrue(g.check_token(u, token))
        u.set_password("Another-strong-pass-9!"); u.save()
        self.assertFalse(g.check_token(u, token))
