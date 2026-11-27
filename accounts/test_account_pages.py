from django.test import TestCase
from django.urls import reverse

from companies.models import Membership
from core.testing import PASSWORD, join, login, make_company, make_user


class AccountPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Acct Co")
        cls.user = make_user("acct_user", full_name="Asha Rao")
        cls.membership = join(cls.user, cls.company, Membership.Role.MANAGER)

    def test_pages_require_sign_in(self):
        for name in ("account_profile", "account_password_change"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("login"), response["Location"])

    def test_profile_shows_identity_and_only_active_workspace_memberships(self):
        other = make_company("Suspended Co", status="SUSPENDED")
        join(self.user, other, Membership.Role.STAFF)
        response = login(self.user, self.membership).get(reverse("account_profile"))
        self.assertContains(response, "acct_user@example.com")
        self.assertContains(response, "Acct Co")
        self.assertNotContains(response, "Suspended Co")

    def test_password_change_succeeds_and_keeps_the_session(self):
        http = login(self.user, self.membership)
        new = "Another-Strong-Pass-987!"
        response = http.post(reverse("account_password_change"), {"old_password": PASSWORD, "new_password1": new, "new_password2": new})
        self.assertRedirects(response, reverse("account_profile"))
        self.assertEqual(http.get(reverse("account_profile")).status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new))

    def test_password_change_rejects_wrong_current_password(self):
        http = login(self.user, self.membership)
        response = http.post(reverse("account_password_change"), {"old_password": "nope", "new_password1": "Another-Strong-Pass-987!", "new_password2": "Another-Strong-Pass-987!"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "password was entered incorrectly")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_shell_exposes_account_menu_and_sidebar_collapse(self):
        response = login(self.user, self.membership).get(reverse("dashboard"))
        self.assertContains(response, reverse("account_profile"))
        self.assertContains(response, "data-nav-collapse")
        self.assertContains(response, "vendor/bootstrap/bootstrap.min.")
        self.assertNotContains(response, "cdn.jsdelivr.net")
