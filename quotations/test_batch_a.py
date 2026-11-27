"""F-14: conversion errors are handled, never a 500."""
from datetime import date
from django.test import TestCase
from django.urls import reverse
from clients.models import Client as BizClient
from companies.models import Company, Membership
from core.testing import join, login, make_company, make_user
from documents.services import next_document_number
from invoices.models import Invoice
from quotations.models import Quotation, QuotationItem


class ConversionErrorHandlingTests(TestCase):
    def setUp(self):
        self.co = make_company("Conv Co")
        self.user = make_user("mgr"); self.m = join(self.user, self.co, Membership.Role.MANAGER)
        self.cl = BizClient.objects.create(company=self.co, name="C")
        self.http = login(self.user, self.m)

    def _accepted(self, state="29"):
        q = Quotation.objects.create(
            company=self.co, client=self.cl, document_number=next_document_number(self.co, "QUOTATION", date.today()),
            document_date=date.today(), subject="s", status="ACCEPTED", place_of_supply_state_code=state, created_by=self.user)
        QuotationItem.objects.create(quotation=q, description="x", quantity=1, unit_price=100, gst_rate=18)
        return q

    def test_unknown_or_foreign_quotation_is_404_not_500(self):
        other = make_company("Other Co"); ou = make_user("ou"); join(ou, other, Membership.Role.ADMIN)
        oc = BizClient.objects.create(company=other, name="OC")
        foreign = Quotation.objects.create(company=other, client=oc, document_number="F/1", document_date=date.today(),
                                           subject="f", status="ACCEPTED", created_by=ou)
        self.assertEqual(self.http.post(reverse("quotation_convert_to_invoice", args=[foreign.pk])).status_code, 404)
        self.assertEqual(self.http.post(reverse("quotation_convert_to_invoice", args=[999999])).status_code, 404)
        foreign.refresh_from_db()
        self.assertEqual(foreign.status, "ACCEPTED")
        self.assertEqual(Invoice.objects.count(), 0)

    def test_missing_company_state_code_gives_message_and_rolls_back(self):
        q = self._accepted()
        Company.objects.filter(pk=self.co.pk).update(state_code="")
        r = self.http.post(reverse("quotation_convert_to_invoice", args=[q.pk]), follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Invoice.objects.count(), 0)
        self.assertIn("state code", " ".join(str(m) for m in r.context["messages"]).lower())

    def test_successful_conversion_still_works(self):
        q = self._accepted()
        r = self.http.post(reverse("quotation_convert_to_invoice", args=[q.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Invoice.objects.get().quotation_id, q.pk)
