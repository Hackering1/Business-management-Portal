"""F-19: managers may edit bank/tax details (business decision), but every change is audited with before/after values."""
from django import forms
from django.test import TestCase
from django.urls import reverse
from companies.models import CompanyDocumentSettings, Membership
from core.testing import join, login, make_company, make_user
from documents.models import AuditEvent

R = Membership.Role
OLD_ACCOUNT, NEW_ACCOUNT = "50100123456789", "60200987654321"


def settings_payload(http, **overrides):
    """Build a valid POST from the current form values, then apply overrides."""
    ctx = http.get(reverse("company_settings")).context
    data = {}
    for form in (ctx["profile_form"], ctx["document_form"]):
        for name, field in form.fields.items():
            if isinstance(field, forms.FileField):
                continue
            value = form.initial.get(name, field.initial)
            if value is True:
                data[name] = "on"
            elif value is False or value is None:
                if value is None:
                    data[name] = ""
            else:
                data[name] = value
    data.update(overrides)
    return data


class SettingsAuditTests(TestCase):
    def setUp(self):
        self.co = make_company("Audit Co")
        self.mgr = make_user("sm"); self.mm = join(self.mgr, self.co, R.MANAGER)
        self.adm = make_user("sa"); self.am = join(self.adm, self.co, R.ADMIN)
        self.staff = make_user("ss"); self.sm = join(self.staff, self.co, R.STAFF)
        s, _ = CompanyDocumentSettings.objects.get_or_create(company=self.co)
        s.bank_account_number, s.bank_ifsc, s.bank_name = OLD_ACCOUNT, "HDFC0000001", "Old Bank"
        s.save()
        self.http = login(self.mgr, self.mm)

    def _events(self, name):
        return list(AuditEvent.objects.filter(company=self.co, event=name))

    def test_manager_can_change_bank_details(self):
        r = self.http.post(reverse("company_settings"), settings_payload(self.http, bank_account_number=NEW_ACCOUNT, bank_ifsc="ICIC0000002"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(CompanyDocumentSettings.objects.get(company=self.co).bank_account_number, NEW_ACCOUNT)

    def test_bank_change_is_audited_with_masked_account_and_old_new_ifsc(self):
        self.http.post(reverse("company_settings"), settings_payload(self.http, bank_account_number=NEW_ACCOUNT, bank_ifsc="ICIC0000002"))
        bank = self._events("COMPANY_BANK_DETAILS_CHANGED")
        self.assertEqual(len(bank), 1)
        text = bank[0].description
        self.assertIn("bank_ifsc: HDFC0000001 -> ICIC0000002", text)
        self.assertIn("bank_account_number: ****6789 -> ****4321", text)
        self.assertEqual(bank[0].actor_id, self.mgr.pk)
        for e in AuditEvent.objects.filter(company=self.co):
            self.assertNotIn(OLD_ACCOUNT, e.description)
            self.assertNotIn(NEW_ACCOUNT, e.description)

    def test_general_event_lists_changed_fields_and_tax_identity(self):
        self.http.post(reverse("company_settings"), settings_payload(self.http, invoice_prefix="TAXINV", address="New address line"))
        general = self._events("COMPANY_SETTINGS_UPDATED")[-1].description
        self.assertIn("invoice_prefix:", general)
        self.assertIn("-> TAXINV", general)
        self.assertIn("address (changed)", general)
        self.assertEqual(self._events("COMPANY_BANK_DETAILS_CHANGED"), [])

    def test_saving_without_changes_records_no_bank_event(self):
        self.http.post(reverse("company_settings"), settings_payload(self.http))
        self.assertEqual(self._events("COMPANY_BANK_DETAILS_CHANGED"), [])
        self.assertIn("no field values changed", self._events("COMPANY_SETTINGS_UPDATED")[-1].description)

    def test_lowercase_resubmission_of_same_gstin_is_not_reported_as_change(self):
        from companies.models import Company
        Company.objects.filter(pk=self.co.pk).update(gstin="29ABCDE1234F1Z5")  # stored normalised
        self.http.post(reverse("company_settings"), settings_payload(self.http, gstin="29abcde1234f1z5"))
        self.assertNotIn("gstin", self._events("COMPANY_SETTINGS_UPDATED")[-1].description)
        self.assertEqual(Company.objects.get(pk=self.co.pk).gstin, "29ABCDE1234F1Z5")

    def test_a_real_ifsc_change_in_lowercase_is_logged_because_it_is_stored_differently(self):
        self.http.post(reverse("company_settings"), settings_payload(self.http, bank_ifsc="hdfc0000001"))
        self.assertEqual(len(self._events("COMPANY_BANK_DETAILS_CHANGED")), 1)

    def test_audit_page_shows_the_change_to_admins_and_staff_remain_blocked(self):
        self.http.post(reverse("company_settings"), settings_payload(self.http, bank_ifsc="ICIC0000002"))
        page = login(self.adm, self.am).get(reverse("company_audit_log"))
        self.assertContains(page, "COMPANY_BANK_DETAILS_CHANGED")
        staff = login(self.staff, self.sm)
        self.assertEqual(staff.get(reverse("company_settings")).status_code, 403)
        self.assertEqual(staff.post(reverse("company_settings"), {}).status_code, 403)
