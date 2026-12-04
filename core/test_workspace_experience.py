from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.test import Client as HttpClient, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from clients.models import Client
from companies.models import Company, Membership
from core.testing import PASSWORD, join, login, make_company, make_user
from documents.models import AuditEvent
from enquiries.models import Enquiry
from invoices.models import Invoice
from payments.models import InvoicePayment


class WorkspaceExperienceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alpha = make_company("Alpha workspace")
        cls.beta = make_company("Beta workspace")
        cls.admin = make_user("ux_admin")
        cls.manager = make_user("ux_manager")
        cls.staff = make_user("ux_staff")
        cls.platform = get_user_model().objects.create_superuser("ux_root", "ux-root@example.test", PASSWORD)
        cls.alpha_client = Client.objects.create(company=cls.alpha, name="Alpha contact")
        cls.beta_client = Client.objects.create(company=cls.beta, name="Beta confidential contact")
        cls.admin_membership = join(cls.admin, cls.alpha, Membership.Role.ADMIN)
        cls.manager_membership = join(cls.manager, cls.alpha, Membership.Role.MANAGER)
        cls.staff_membership = join(cls.staff, cls.alpha, Membership.Role.STAFF)
        cls.beta_membership = join(cls.admin, cls.beta, Membership.Role.STAFF)
        cls.alpha_invoice = cls.create_invoice(cls.admin, cls.alpha_client, "INV-ALPHA")
        cls.staff_invoice = cls.create_invoice(cls.staff, cls.alpha_client, "INV-STAFF")
        cls.beta_invoice = cls.create_invoice(cls.admin, cls.beta_client, "INV-PRIVATE-BETA")
        cls.assigned_enquiry = Enquiry.objects.create(
            company=cls.alpha, client=cls.alpha_client, title="Assigned enquiry", enquiry_number="ENQ-ASSIGNED",
            created_by=cls.admin, assigned_to=cls.staff,
        )
        Enquiry.objects.create(
            company=cls.alpha, client=cls.alpha_client, title="Private peer enquiry", enquiry_number="ENQ-PEER",
            created_by=cls.admin,
        )

    @classmethod
    def create_invoice(cls, user, client, number):
        return Invoice.objects.create(
            company=client.company, client=client, document_number=number, document_date=timezone.localdate(),
            created_by=user, status=Invoice.Status.ISSUED, grand_total=Decimal("1000.00"),
        )

    def test_platform_menu_and_direct_routes_exclude_company_operations(self):
        stale = join(self.platform, self.alpha, Membership.Role.ADMIN)
        http = login(self.platform, stale)
        for name in ("dashboard", "payment_list", "payment_create", "client_list", "company_settings", "company_team", "report_dashboard"):
            with self.subTest(endpoint=name):
                self.assertRedirects(http.get(reverse(name)), reverse("company_admin_list"), fetch_redirect_response=False)
        self.assertNotIn("active_membership_id", http.session)
        response = http.get(reverse("company_admin_list"))
        self.assertContains(response, "System administration")
        self.assertContains(response, reverse("admin:index"))
        self.assertNotContains(response, f'href="{reverse("payment_list")}"')
        self.assertNotContains(response, f'href="{reverse("company_select")}"')
        for route, args in (("invoice_detail", [self.alpha_invoice.pk]),
                            ("document_download", ["invoice", self.alpha_invoice.pk])):
            self.assertRedirects(http.post(reverse(route, args=args)), reverse("company_admin_list"), fetch_redirect_response=False)

    def test_platform_overview_is_login_destination_and_platform_only(self):
        http = HttpClient()
        response = http.post(reverse("login"), {"username": self.platform.username, "password": PASSWORD}, follow=True)
        self.assertEqual(response.redirect_chain[-1], (reverse("platform_overview"), 302))
        self.assertContains(response, "Platform overview")
        self.assertContains(response, self.alpha.name)
        self.assertNotContains(response, f'href="{reverse("invoice_list")}"')

        workspace = login(self.admin, self.admin_membership)
        self.assertEqual(workspace.get(reverse("platform_overview")).status_code, 403)
        self.assertRedirects(workspace.get(reverse("home")), reverse("dashboard"))

    def test_sign_in_opens_the_only_active_workspace_for_every_company_role(self):
        self.beta_membership.is_active = False
        self.beta_membership.save(update_fields=["is_active"])
        for user, member in ((self.admin, self.admin_membership), (self.manager, self.manager_membership),
                             (self.staff, self.staff_membership)):
            with self.subTest(role=member.role):
                http = HttpClient()
                response = http.post(reverse("login"), {"username": user.username, "password": PASSWORD})
                self.assertRedirects(response, reverse("dashboard"))
                self.assertEqual(http.session["active_membership_id"], member.pk)

    def test_multiple_workspaces_still_require_selection_and_cannot_create_workspaces(self):
        http = HttpClient()
        response = http.post(reverse("login"), {"username": self.admin.username, "password": PASSWORD}, follow=True)
        self.assertEqual(response.redirect_chain[-1], (reverse("company_select"), 302))
        self.assertNotIn("active_membership_id", http.session)
        self.assertNotContains(response, reverse("company_create"))
        self.assertEqual(http.post(reverse("company_create"), {"name": "Unauthorized"}).status_code, 403)
        self.assertFalse(Company.objects.filter(name="Unauthorized").exists())

    def test_system_register_points_to_the_company_workspace(self):
        platform = HttpClient()
        platform.force_login(self.platform)
        access = reverse("platform_workspace_access")
        response = platform.get(reverse("admin:invoices_invoice_changelist"))
        self.assertContains(response, "Read-only records across company workspaces.")
        self.assertContains(response, f'href="{access}"')
        self.assertNotContains(response, reverse("admin:invoices_invoice_add"))

        response = platform.get(access)
        self.assertContains(response, "Sign in to workspace")
        self.assertContains(response, self.alpha.name)
        self.assertContains(response, self.admin.email)
        self.assertContains(response, reverse("platform_workspace_signin", args=[self.alpha.pk]))

        workspace = login(self.admin, self.admin_membership)
        self.assertEqual(workspace.get(access).status_code, 403)

    def test_workspace_handoff_checks_membership_after_signin(self):
        switch = reverse("platform_workspace_signin", args=[self.alpha.pk])
        for user, expected_route, can_enter in (
            (self.admin, "dashboard", True),
            (make_user("outside_alpha"), "home", False),
            (self.platform, "home", False),
        ):
            with self.subTest(user=user.username):
                http = HttpClient()
                http.force_login(self.platform)
                self.assertEqual(http.get(switch).status_code, 405)
                self.assertRedirects(http.post(switch), reverse("login"))
                self.assertNotIn("_auth_user_id", http.session)
                response = http.post(reverse("login"), {"username": user.username, "password": PASSWORD})
                self.assertRedirects(response, reverse(expected_route), fetch_redirect_response=False)
                self.assertEqual("active_membership_id" in http.session, can_enter)

        workspace = login(self.admin, self.admin_membership)
        self.assertEqual(workspace.post(switch).status_code, 403)
        pending = make_company("Pending workspace", status=Company.Status.PENDING)
        platform = HttpClient()
        platform.force_login(self.platform)
        self.assertEqual(platform.post(reverse("platform_workspace_signin", args=[pending.pk])).status_code, 404)

    def test_system_group_editor_persists_selected_permissions(self):
        http = HttpClient()
        http.force_login(self.platform)
        add_group = reverse("admin:auth_group_add")
        response = http.get(add_group)
        self.assertContains(response, "Search permissions")
        self.assertContains(response, "Show selected only")

        view_invoice = Permission.objects.get(content_type__app_label="invoices", codename="view_invoice")
        change_invoice = Permission.objects.get(content_type__app_label="invoices", codename="change_invoice")
        response = http.post(add_group, {"name": "Finance review", "permissions": [view_invoice.pk], "_save": "Save"})
        self.assertRedirects(response, reverse("admin:auth_group_changelist"))
        group = Group.objects.get(name="Finance review")
        self.assertEqual(list(group.permissions.all()), [view_invoice])

        change_group = reverse("admin:auth_group_change", args=[group.pk])
        response = http.post(change_group, {"name": group.name, "permissions": [change_invoice.pk], "_save": "Save"})
        self.assertRedirects(response, reverse("admin:auth_group_changelist"))
        self.assertEqual(list(group.permissions.all()), [change_invoice])

    def test_company_roles_get_role_specific_navigation(self):
        for user, membership, team, settings in (
            (self.admin, self.admin_membership, True, True),
            (self.manager, self.manager_membership, False, True),
            (self.staff, self.staff_membership, False, False),
        ):
            with self.subTest(role=membership.role):
                http = login(user, membership)
                response = http.get(reverse("dashboard"))
                self.assertContains(response, reverse("payment_list"))
                self.assertContains(response, reverse("company_select"))
                self.assertNotContains(response, reverse("company_admin_list"))
                for name, allowed in (("company_team", team), ("company_settings", settings), ("company_audit_log", settings)):
                    url = reverse(name)
                    if allowed:
                        self.assertContains(response, f'href="{url}"')
                        self.assertEqual(http.get(url).status_code, 200)
                    else:
                        self.assertNotContains(response, f'href="{url}"')
                        self.assertEqual(http.get(url).status_code, 403)
                self.assertEqual(http.get(reverse("company_admin_detail", args=[self.alpha.pk])).status_code, 403)

    def test_company_detail_only_shows_members_of_requested_company(self):
        http = HttpClient()
        http.force_login(self.platform)
        AuditEvent.objects.create(company=self.alpha, actor=self.platform, event="COMPANY_ACTIVATED", description="Alpha was activated")
        AuditEvent.objects.create(company=self.beta, actor=self.platform, event="COMPANY_ACTIVATED", description="Beta was activated")
        AuditEvent.objects.create(company=self.alpha, actor=self.admin, event="PAYMENT_RECORDED", description="Internal financial event")
        response = http.get(reverse("company_admin_detail", args=[self.alpha.pk]))
        self.assertContains(response, self.manager.email)
        self.assertContains(response, "Alpha was activated")
        self.assertNotContains(response, "Beta was activated")
        self.assertNotContains(response, "Internal financial event")
        self.assertEqual(http.get(reverse("company_admin_detail", args=[999999])).status_code, 404)

    def test_company_list_filter_is_separate_from_platform_status_totals(self):
        pending = make_company("Pending onboarding", status=Company.Status.PENDING)
        http = HttpClient()
        http.force_login(self.platform)
        response = http.get(reverse("company_admin_list"), {"q": "onboarding", "status": Company.Status.PENDING})
        self.assertContains(response, reverse("company_admin_detail", args=[pending.pk]))
        self.assertNotContains(response, reverse("company_admin_detail", args=[self.alpha.pk]))
        self.assertEqual(response.context["metrics"]["active"], 2)

    def test_lifecycle_actions_render_csrf_and_remain_post_only(self):
        http = HttpClient(enforce_csrf_checks=True)
        http.force_login(self.platform)
        detail = reverse("company_admin_detail", args=[self.alpha.pk])
        self.assertContains(http.get(detail), 'name="csrfmiddlewaretoken"')
        action = reverse("company_suspend", args=[self.alpha.pk])
        self.assertEqual(http.get(action).status_code, 405)
        self.assertEqual(http.post(action).status_code, 403)
        self.alpha.refresh_from_db()
        self.assertTrue(self.alpha.status == Company.Status.ACTIVE)
        response = http.post(action, {"csrfmiddlewaretoken": http.cookies["csrftoken"].value})
        self.assertEqual(response.status_code, 302)
        self.alpha.refresh_from_db()
        self.assertEqual(self.alpha.status, Company.Status.SUSPENDED)

    def test_switching_companies_refreshes_visible_role_and_rejects_foreign_records(self):
        http = login(self.admin, self.admin_membership)
        selection = reverse("company_select")
        self.assertContains(http.get(selection), "Alpha workspace")
        self.assertEqual(http.post(selection, {"membership": self.beta_membership.pk}).status_code, 302)
        response = http.get(reverse("dashboard"))
        self.assertContains(response, "Beta workspace")
        self.assertContains(response, "INV-PRIVATE-BETA")
        self.assertNotContains(response, "INV-ALPHA")
        self.assertEqual(http.get(reverse("company_team")).status_code, 403)
        self.assertEqual(http.get(reverse("invoice_detail", args=[self.alpha_invoice.pk])).status_code, 404)
        bad = http.post(selection, {"membership": self.manager_membership.pk})
        self.assertContains(bad, "Select a valid choice")
        self.assertEqual(http.session["active_membership_id"], self.beta_membership.pk)

    def test_selection_does_not_render_platform_or_payment_links_without_active_company(self):
        http = HttpClient()
        http.force_login(make_user("no_ux_membership"))
        response = http.get(reverse("company_select"))
        self.assertContains(response, "No active workspaces")
        self.assertNotContains(response, reverse("payment_list"))
        self.assertNotContains(response, reverse("company_admin_list"))
        self.assertRedirects(http.get(reverse("payment_list")), reverse("company_select"), fetch_redirect_response=False)

    def test_invalid_stored_role_is_rejected_at_selection_and_resolution(self):
        Membership.objects.filter(pk=self.staff_membership.pk).update(role="UNKNOWN")
        http = login(self.staff, self.staff_membership)
        self.assertRedirects(http.get(reverse("dashboard")), reverse("company_select"), fetch_redirect_response=False)
        self.assertNotIn("active_membership_id", http.session)
        response = http.post(reverse("company_select"), {"membership": self.staff_membership.pk})
        self.assertContains(response, "No active workspaces")
        self.assertNotIn("active_membership_id", http.session)

    def test_staff_recent_activity_shows_only_owned_documents(self):
        http = login(self.staff, self.staff_membership)
        response = http.get(reverse("dashboard"))
        self.assertContains(response, "INV-STAFF")
        for private_record in ("INV-ALPHA", "INV-PRIVATE-BETA", "ENQ-PEER", "ENQ-ASSIGNED"):
            self.assertNotContains(response, private_record)

    def test_shared_document_route_highlights_its_module_and_blocks_foreign_objects(self):
        http = login(self.admin, self.admin_membership)
        active = http.get(reverse("document_preview", args=["invoice", self.alpha_invoice.pk]))
        self.assertContains(active, f'href="{reverse("invoice_list")}" aria-current="location"')
        for name in ("document_preview", "document_email", "document_download", "document_duplicate", "document_finalize"):
            url = reverse(name, args=["invoice", self.beta_invoice.pk])
            response = http.get(url) if name in ("document_preview", "document_email") else http.post(url)
            self.assertEqual(response.status_code, 404, name)

    def test_payment_pagination_preserves_query_and_tenant_scope(self):
        for index in range(17):
            InvoicePayment.objects.create(
                company=self.alpha, invoice=self.alpha_invoice, payment_date=timezone.localdate(),
                amount=Decimal("1.00"), reference=f"batch {index}", received_by=self.admin,
            )
        InvoicePayment.objects.create(
            company=self.beta, invoice=self.beta_invoice, payment_date=timezone.localdate(),
            amount=Decimal("1.00"), reference="batch private", received_by=self.admin,
        )
        http = login(self.admin, self.admin_membership)
        first = http.get(reverse("payment_list"), {"q": "batch"})
        self.assertContains(first, 'href="?q=batch&amp;page=2"')
        second = http.get(reverse("payment_list"), {"q": "batch", "page": 2})
        self.assertContains(second, "Page 2 of 2")
        self.assertNotContains(second, "batch private")
        self.assertEqual(second.context["page_obj"].paginator.count, 17)

    def test_invoice_list_values_do_not_issue_payment_queries_per_row(self):
        http = login(self.admin, self.admin_membership)
        url = reverse("invoice_list")
        with CaptureQueriesContext(connection) as before:
            self.assertEqual(http.get(url).status_code, 200)
        extra = self.create_invoice(self.admin, self.alpha_client, "INV-ADDITIONAL")
        InvoicePayment.objects.create(
            company=self.alpha, invoice=extra, payment_date=timezone.localdate(),
            amount=Decimal("200.00"), received_by=self.admin,
        )
        with CaptureQueriesContext(connection) as after:
            response = http.get(url)
        self.assertEqual(len(before), len(after))
        self.assertContains(response, "Partially paid")
        self.assertContains(response, "800.00")

    def test_platform_account_cannot_be_designated_as_a_company_admin(self):
        http = HttpClient()
        http.force_login(self.platform)
        response = http.post(reverse("company_create"), {
            "name": "Invalid platform assignment",
            "admin_email": self.platform.email,
            "admin_full_name": "Platform identity",
        })
        self.assertContains(response, "Choose a company administrator account")
        self.assertFalse(Company.objects.filter(name="Invalid platform assignment").exists())

    def test_legacy_platform_membership_cannot_enable_platform_account(self):
        pending = make_company("Legacy onboarding", status=Company.Status.PENDING)
        old = make_user("disabled_ux_platform", is_platform_admin=True, is_active=False)
        old.set_unusable_password()
        old.save(update_fields=["password"])
        join(old, pending, Membership.Role.ADMIN)
        http = HttpClient()
        http.force_login(self.platform)
        response = http.post(reverse("company_activate", args=[pending.pk]), follow=True)
        self.assertContains(response, "A platform account is listed as a company administrator.")
        old.refresh_from_db()
        self.assertFalse(old.is_active)
        self.assertFalse(old.has_usable_password())
