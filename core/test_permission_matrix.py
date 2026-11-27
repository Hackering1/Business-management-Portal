"""F-23: one explicit role-by-endpoint matrix, so an accidental permission change fails a test."""
from datetime import date
from django.test import TestCase
from django.urls import reverse
from clients.models import Client as BizClient
from companies.models import Membership
from core.testing import join, login, make_company, make_user
from invoices.models import Invoice

R = Membership.Role
OK, FORBIDDEN = {200}, {403}

# endpoint name -> allowed roles (everything else must be 403)
GET_MATRIX = {
    "company_team": {R.ADMIN},
    "company_team_invite": {R.ADMIN},
    "company_audit_log": {R.ADMIN, R.MANAGER},
    "company_settings": {R.ADMIN, R.MANAGER},
    "payment_create": {R.ADMIN, R.MANAGER},
    "payment_list": {R.ADMIN, R.MANAGER, R.STAFF},  # STAFF see only payments on their own invoices
    "client_create": {R.ADMIN, R.MANAGER},
    "client_list": {R.ADMIN, R.MANAGER, R.STAFF},
    "invoice_list": {R.ADMIN, R.MANAGER, R.STAFF},
    "invoice_create": {R.ADMIN, R.MANAGER, R.STAFF},
    "report_dashboard": {R.ADMIN, R.MANAGER, R.STAFF},
}


class PermissionMatrixTests(TestCase):
    def setUp(self):
        self.co = make_company("Matrix Co")
        self.clients = {}
        for role in (R.ADMIN, R.MANAGER, R.STAFF):
            u = make_user(f"m_{role.lower()}"); m = join(u, self.co, role)
            self.clients[role] = login(u, m)

    def test_get_endpoints_per_role(self):
        for name, allowed in GET_MATRIX.items():
            for role, http in self.clients.items():
                with self.subTest(endpoint=name, role=role):
                    status = http.get(reverse(name)).status_code
                    if role in allowed:
                        self.assertEqual(status, 200)
                    else:
                        self.assertEqual(status, 403)

    def test_finalize_and_cancel_are_not_available_to_staff(self):
        cl = BizClient.objects.create(company=self.co, name="C")
        staff_user = self.co.memberships.get(role=R.STAFF).user
        draft = Invoice.objects.create(company=self.co, client=cl, document_number="M/1", document_date=date.today(), created_by=staff_user)
        issued = Invoice.objects.create(company=self.co, client=cl, document_number="M/2", document_date=date.today(),
                                        status="ISSUED", created_by=staff_user)
        staff = self.clients[R.STAFF]
        self.assertEqual(staff.post(reverse("document_finalize", args=["invoice", draft.pk])).status_code, 403)
        self.assertEqual(staff.post(reverse("invoice_cancel", args=[issued.pk])).status_code, 403)
        draft.refresh_from_db(); issued.refresh_from_db()
        self.assertEqual((draft.status, issued.status), ("DRAFT", "ISSUED"))

    def test_staff_sees_only_own_documents_but_manager_sees_all(self):
        cl = BizClient.objects.create(company=self.co, name="C")
        mgr_user = self.co.memberships.get(role=R.MANAGER).user
        Invoice.objects.create(company=self.co, client=cl, document_number="MINE-OTHER", document_date=date.today(), created_by=mgr_user)
        self.assertNotContains(self.clients[R.STAFF].get(reverse("invoice_list")), "MINE-OTHER")
        self.assertContains(self.clients[R.MANAGER].get(reverse("invoice_list")), "MINE-OTHER")
