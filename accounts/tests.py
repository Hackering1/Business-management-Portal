from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class AuthenticationTests(TestCase):
    def test_login_page_loads(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Forgot password?")

    def test_password_reset_page_loads(self):
        response = self.client.get(reverse("password_reset"))
        self.assertEqual(response.status_code, 200)

    def test_user_email_is_unique(self):
        User.objects.create_user(
            username="one", email="same@example.com", password="Test-pass-123"
        )
        # The database unique constraint is the final authority; verify a second
        # user cannot be created with the same address in a nested savepoint.
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(
                    username="two", email="same@example.com", password="Test-pass-123"
                )

    def test_login_accepts_email_when_username_is_different(self):
        User.objects.create_user(
            username="internal-user-01",
            email="person@example.com",
            password="Test-pass-123",
        )
        response = self.client.post(reverse("login"), {
            "username": "PERSON@example.com",
            "password": "Test-pass-123",
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    def test_login_accepts_username(self):
        User.objects.create_user(
            username="internal-user-02",
            email="another@example.com",
            password="Test-pass-123",
        )
        response = self.client.post(reverse("login"), {
            "username": "internal-user-02",
            "password": "Test-pass-123",
        })
        self.assertEqual(response.status_code, 302)

    def test_repeated_failed_logins_are_throttled(self):
        from django.core.cache import cache
        cache.clear()
        User.objects.create_user(username="throttle-user", email="throttle@example.com", password="Strong-pass-123")
        for _ in range(5):
            self.client.post(reverse("login"), {"username": "throttle-user", "password": "incorrect"})
        response = self.client.post(reverse("login"), {"username": "throttle-user", "password": "Strong-pass-123"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Too many unsuccessful sign-in attempts")
        cache.clear()

    def test_password_reset_requests_are_throttled(self):
        from django.core.cache import cache
        cache.clear()
        for _ in range(3):
            self.client.post(reverse("password_reset"), {"email": "reset-target@example.com"})
        response = self.client.post(reverse("password_reset"), {"email": "reset-target@example.com"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Too many password-reset requests")
        cache.clear()
