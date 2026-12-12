"""Regression tests for the Phase 6 audit fixes (F-01 draft-edit persistence, F-04 duplicate)."""
from datetime import date
from decimal import Decimal
from django.test import Client as HttpClient, TestCase
from django.urls import reverse
from accounts.models import User
from clients.models import Client as BizClient
from companies.models import Company, Membership
from vendors.models import Vendor

PW = "Strong-pass-123!xyz"


def _login(user, membership):
    c = HttpClient()
    c.force_login(user)
    s = c.session
    s["active_membership_id"] = membership.pk
    s.save()
    return c


def _items(rows, initial=0):
    d = {"items-TOTAL_FORMS": len(rows), "items-INITIAL_FORMS": initial, "items-MIN_NUM_FORMS": 1, "items-MAX_NUM_FORMS": 1000}
    for i, row in enumerate(rows):
        for k, v in row.items():
            d[f"items-{i}-{k}"] = v
    return d


ROW = dict(description="Widget", hsn_sac="1234", quantity="2", unit="Nos", unit_price="100.00", discount_percent="0", gst_rate="18")

# app -> (create url, edit url, list of editable header fields, party model field, parent fk name)
KINDS = {
    "quotation": dict(
        party="client", fk="quotation",
        extra={"subject": "S1", "valid_until": "", "enquiry": "", "enquiry_reference_number": "RFQ/2026-001"},
        changed={"subject": "S2", "enquiry_reference_number": "RFQ/2026-002 & Co"},
    ),
    "invoice": dict(party="client", fk="invoice", extra={"quotation": "", "due_date": ""}, changed={}),
    "purchase_order": dict(party="vendor", fk="purchase_order", extra={"expected_delivery_date": "", "delivery_address": "Addr 1"}, changed={"delivery_address": "Addr 2"}),
}


class DraftEditPersistsHeaderFieldsTests(TestCase):
    """F-01: editing a draft must persist every header field, not only the line items."""

    def setUp(self):
        self.co = Company.objects.create(name="Edit Co", status=Company.Status.ACTIVE, state_code="29")
        self.user = User.objects.create_user("mgr", "mgr@example.com", PW)
        self.m = Membership.objects.create(user=self.user, company=self.co, role=Membership.Role.MANAGER)
        self.client_a = BizClient.objects.create(company=self.co, name="Client A")
        self.client_b = BizClient.objects.create(company=self.co, name="Client B")
        self.vendor_a = Vendor.objects.create(company=self.co, name="Vendor A")
        self.vendor_b = Vendor.objects.create(company=self.co, name="Vendor B")
        self.http = _login(self.user, self.m)

    def _party(self, kind, which):
        return {"client": (self.client_a, self.client_b), "vendor": (self.vendor_a, self.vendor_b)}[KINDS[kind]["party"]][which]

    def test_header_changes_are_saved_for_every_document_type(self):
        from django.apps import apps
        models = {"quotation": "quotations.Quotation", "invoice": "invoices.Invoice", "purchase_order": "purchase_orders.PurchaseOrder"}
        for kind, cfg in KINDS.items():
            with self.subTest(kind=kind):
                model = apps.get_model(models[kind])
                data = {cfg["party"]: self._party(kind, 0).pk, "document_date": date.today().isoformat(),
                        "place_of_supply_state_code": "29", "terms": "orig terms", "notes": "orig notes", **cfg["extra"]}
                data.update(_items([ROW]))
                r = self.http.post(reverse(f"{kind}_create"), data)
                self.assertEqual(r.status_code, 302)
                doc = model.objects.latest("pk")
                if kind == "quotation":
                    self.assertEqual(doc.enquiry_reference_number, "RFQ/2026-001")
                    self.assertIsNone(doc.enquiry_id)
                self.assertEqual(doc.cgst_total + doc.sgst_total, doc.tax_total)
                self.assertEqual(doc.igst_total, 0)
                item = doc.items.get()

                edit = dict(data, revision=doc.updated_at.isoformat())
                edit.update({cfg["party"]: self._party(kind, 1).pk, "place_of_supply_state_code": "27",
                             "terms": "new terms", "notes": "new notes", **cfg["changed"]})
                edit.update(_items([{**ROW, "id": item.pk, cfg["fk"]: doc.pk, "quantity": "5"}], initial=1))
                r = self.http.post(reverse(f"{kind}_edit", args=[doc.pk]), edit)
                self.assertEqual(r.status_code, 302)
                doc.refresh_from_db()
                self.assertEqual(getattr(doc, f"{cfg['party']}_id"), self._party(kind, 1).pk)
                self.assertEqual(doc.place_of_supply_state_code, "27")
                self.assertEqual(doc.terms, "new terms")
                self.assertEqual(doc.notes, "new notes")
                for field, value in cfg["changed"].items():
                    self.assertEqual(getattr(doc, field), value)
                if kind == "quotation":
                    for route, args in (("quotation_detail", [doc.pk]), ("document_preview", [kind, doc.pk])):
                        response = self.http.get(reverse(route, args=args))
                        self.assertContains(response, "Enquiry Ref No.")
                        self.assertContains(response, "RFQ/2026-002 &amp; Co")
                # GST type must follow the *saved* place of supply (inter-state => IGST only).
                self.assertEqual(doc.cgst_total, 0)
                self.assertEqual(doc.sgst_total, 0)
                self.assertGreater(doc.igst_total, 0)
                self.assertEqual(doc.items.get().quantity, 5)

    def test_manual_parties_save_with_all_document_types(self):
        from django.apps import apps

        labels = {"quotation": "quotations.Quotation", "invoice": "invoices.Invoice",
                  "purchase_order": "purchase_orders.PurchaseOrder"}
        for kind, cfg in KINDS.items():
            with self.subTest(kind=kind):
                party_name = f"Counterparty for {kind}"
                data = {
                    cfg["party"]: self._party(kind, 0).pk,
                    "party_entry": "manual", "manual_party_name": party_name,
                    "manual_party_email": "contact@example.test", "manual_party_address": "12 Test Road",
                    "document_date": date.today().isoformat(), "place_of_supply_state_code": "29",
                    **cfg["extra"], **_items([ROW]),
                }
                response = self.http.post(reverse(f"{kind}_create"), data)
                self.assertEqual(response.status_code, 302)
                doc = apps.get_model(labels[kind]).objects.latest("pk")
                party = getattr(doc, cfg["party"])
                self.assertEqual((party.company_id, party.name, party.address, party.email),
                                 (self.co.pk, party_name, "12 Test Road", "contact@example.test"))
                option = self.http.get(reverse(f"{kind}_create")).context["form"].fields[cfg["party"]]
                self.assertTrue(option.queryset.filter(pk=party.pk).exists())

    def test_party_creation_rolls_back_with_a_failed_document(self):
        data = {
            "party_entry": "manual", "manual_party_name": "Should not be saved",
            "document_date": date.today().isoformat(), "place_of_supply_state_code": "",
            **_items([ROW]),
        }
        response = self.http.post(reverse("invoice_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertFalse(BizClient.objects.filter(company=self.co, name="Should not be saved").exists())

    def test_finalized_document_cannot_be_overwritten_by_stale_edit_form(self):
        from quotations.models import Quotation
        q = Quotation.objects.create(company=self.co, client=self.client_a, document_number="Q/1", document_date=date.today(),
                                     subject="keep", status="ISSUED", created_by=self.user)
        r = self.http.post(reverse("quotation_edit", args=[q.pk]), {"subject": "hacked"})
        self.assertEqual(r.status_code, 302)
        q.refresh_from_db()
        self.assertEqual(q.subject, "keep")


class DuplicateDraftTests(TestCase):
    """F-04: duplicate must work for all three document types."""

    def test_duplicate_each_document_type(self):
        from invoices.models import Invoice, InvoiceItem
        from purchase_orders.models import PurchaseOrder, PurchaseOrderItem
        from quotations.models import Quotation, QuotationItem
        co = Company.objects.create(name="Dup Co", status=Company.Status.ACTIVE, state_code="29")
        u = User.objects.create_user("dup", "dup@example.com", PW)
        m = Membership.objects.create(user=u, company=co, role=Membership.Role.MANAGER)
        cl = BizClient.objects.create(company=co, name="C"); v = Vendor.objects.create(company=co, name="V")
        base = dict(company=co, document_date=date.today(), created_by=u, place_of_supply_state_code="29")
        q = Quotation.objects.create(client=cl, document_number="Q/9", subject="s", **base)
        i = Invoice.objects.create(client=cl, document_number="I/9", **base)
        p = PurchaseOrder.objects.create(vendor=v, document_number="P/9", **base)
        QuotationItem.objects.create(quotation=q, description="x", quantity=1, unit_price=100, gst_rate=18)
        InvoiceItem.objects.create(invoice=i, description="x", quantity=1, unit_price=100, gst_rate=18)
        PurchaseOrderItem.objects.create(purchase_order=p, description="x", quantity=1, unit_price=100, gst_rate=18)
        http = _login(u, m)
        for app, doc, model in (("quotation", q, Quotation), ("invoice", i, Invoice), ("purchase_order", p, PurchaseOrder)):
            with self.subTest(app=app):
                r = http.post(reverse("document_duplicate", args=[app, doc.pk]))
                self.assertEqual(r.status_code, 302)
                self.assertEqual(model.objects.count(), 2)
                copy = model.objects.exclude(pk=doc.pk).get()
                self.assertEqual(copy.status, "DRAFT")
                self.assertEqual(copy.items.count(), 1)
                self.assertEqual(copy.grand_total, Decimal("118.00"))
                copy.delete()
