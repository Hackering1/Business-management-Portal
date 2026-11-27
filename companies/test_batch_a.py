"""F-17 (no enumeration / no privileged adoption) and F-18 (activation never re-enables a disabled account)."""
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from accounts.models import User
from companies.models import Company, Membership
from core.testing import PASSWORD, join, login, make_company, make_user

R = Membership.Role


class InviteEnumerationTests(TestCase):
    def setUp(self):
        self.co = make_company("Team A")
        self.admin = make_user("ta"); self.m = join(self.admin, self.co, R.ADMIN)
        other = make_company("Team B")
        self.other_user = make_user("tenantb", "other@secret-corp.example"); join(self.other_user, other, R.ADMIN)
        self.platform = make_user("plat", "plat@example.com", is_platform_admin=True)
        self.staff_user = make_user("djstaff", "djstaff@example.com", is_staff=True)
        self.disabled = make_user("off", "disabled@example.com", is_active=False)
        self.http = login(self.admin, self.m)

    def _invite(self, email, role="STAFF"):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.http.post(reverse("company_team_invite"), {"email": email, "full_name": "X", "role": role}, follow=True)
        return r, [str(m) for m in r.context["messages"]]

    def test_message_is_identical_for_new_existing_privileged_and_disabled(self):
        outcomes = {}
        for label, email in (("new", "brand-new@example.com"), ("other_tenant", "other@secret-corp.example"),
                             ("platform", "plat@example.com"), ("django_staff", "djstaff@example.com"),
                             ("disabled", "disabled@example.com")):
            r, msgs = self._invite(email)
            self.assertEqual(r.status_code, 200)
            # Strip the address itself: everything else must be the same text.
            outcomes[label] = [m.replace(email, "<email>") for m in msgs]
        self.assertEqual(len({tuple(v) for v in outcomes.values()}), 1, outcomes)

    def test_platform_staff_and_disabled_accounts_are_never_attached(self):
        for email in ("plat@example.com", "djstaff@example.com", "disabled@example.com"):
            self._invite(email)
        self.assertFalse(Membership.objects.filter(company=self.co, user__in=[self.platform, self.staff_user, self.disabled]).exists())

    def test_existing_eligible_user_is_added_and_notified(self):
        mail.outbox = []
        self._invite("other@secret-corp.example")
        self.assertTrue(Membership.objects.filter(company=self.co, user=self.other_user, is_active=True).exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("added", mail.outbox[0].subject.lower())
        self.assertEqual(mail.outbox[0].to, ["other@secret-corp.example"])

    def test_new_user_gets_password_setup_email_not_added_notice(self):
        mail.outbox = []
        self._invite("brand-new@example.com")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("password", mail.outbox[0].subject.lower())

    def test_invite_email_case_does_not_create_duplicate_account(self):
        self._invite("Other@Secret-Corp.example")
        self.assertEqual(User.objects.filter(email__iexact="other@secret-corp.example").count(), 1)


class ActivationDoesNotReenableDisabledAccountsTests(TestCase):
    def setUp(self):
        self.platform = User.objects.create_superuser("pa", "pa@example.com", PASSWORD)
        self.http = login(self.platform, Membership(pk=0)) if False else None
        from django.test import Client
        self.http = Client(); self.http.login(username="pa", password=PASSWORD)

    def test_disabled_admin_with_real_password_stays_disabled_and_is_flagged(self):
        company = Company.objects.create(name="Pending Co", status=Company.Status.PENDING)
        victim = make_user("locked_admin", "locked@example.com", is_active=False)
        join(victim, company, R.ADMIN)
        r = self.http.post(reverse("company_activate", args=[company.pk]), follow=True)
        victim.refresh_from_db(); company.refresh_from_db()
        self.assertFalse(victim.is_active)
        self.assertEqual(company.status, Company.Status.ACTIVE)
        self.assertIn("NOT re-enabled", " ".join(str(m) for m in r.context["messages"]))

    def test_active_admin_is_untouched(self):
        company = Company.objects.create(name="Pending Co2", status=Company.Status.PENDING)
        ok = make_user("fine_admin", "fine@example.com")
        join(ok, company, R.ADMIN)
        self.http.post(reverse("company_activate", args=[company.pk]))
        ok.refresh_from_db()
        self.assertTrue(ok.is_active)
        self.assertTrue(ok.check_password(PASSWORD))


class TeamRoleChangeTests(TestCase):
    """F-23: role change and revocation paths that previously had no tests."""

    def setUp(self):
        self.co = make_company("Role Co")
        self.admin = make_user("r_admin"); self.am = join(self.admin, self.co, R.ADMIN)
        self.second = make_user("r_admin2"); self.sm = join(self.second, self.co, R.ADMIN)
        self.staff = make_user("r_staff"); self.stm = join(self.staff, self.co, R.STAFF)
        self.http = login(self.admin, self.am)

    def test_promote_and_demote_with_another_admin_present(self):
        self.http.post(reverse("company_team_change_role", args=[self.stm.pk]), {"role": "MANAGER"})
        self.stm.refresh_from_db(); self.assertEqual(self.stm.role, R.MANAGER)
        self.http.post(reverse("company_team_change_role", args=[self.sm.pk]), {"role": "STAFF"})
        self.sm.refresh_from_db(); self.assertEqual(self.sm.role, R.STAFF)

    def test_last_admin_cannot_be_demoted_or_revoked(self):
        self.sm.role = R.STAFF; self.sm.save()
        self.http.post(reverse("company_team_change_role", args=[self.am.pk]), {"role": "STAFF"})
        self.http.post(reverse("company_team_revoke", args=[self.am.pk]))
        self.am.refresh_from_db()
        self.assertEqual((self.am.role, self.am.is_active), (R.ADMIN, True))

    def test_revoked_member_loses_access_immediately(self):
        member_http = login(self.staff, self.stm)
        self.assertEqual(member_http.get(reverse("client_list")).status_code, 200)
        self.http.post(reverse("company_team_revoke", args=[self.stm.pk]))
        self.assertNotEqual(member_http.get(reverse("client_list")).status_code, 200)

    def test_demoted_admin_loses_admin_pages_immediately(self):
        second_http = login(self.second, self.sm)
        self.assertEqual(second_http.get(reverse("company_team")).status_code, 200)
        self.http.post(reverse("company_team_change_role", args=[self.sm.pk]), {"role": "STAFF"})
        self.assertEqual(second_http.get(reverse("company_team")).status_code, 403)

    def test_reinviting_revoked_member_reactivates_with_new_role(self):
        self.http.post(reverse("company_team_revoke", args=[self.stm.pk]))
        self.http.post(reverse("company_team_invite"), {"email": self.staff.email, "full_name": "", "role": "MANAGER"})
        self.stm.refresh_from_db()
        self.assertEqual((self.stm.is_active, self.stm.role), (True, R.MANAGER))
