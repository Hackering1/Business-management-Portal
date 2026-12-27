from datetime import date
from io import StringIO
from tempfile import TemporaryDirectory

from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings

from clients.models import Client
from companies.models import CompanyBranch
from core.testing import make_company, make_user
from documents.models import AuditEvent, DocumentAttachment, DocumentSequence
from invoices.models import Invoice
from quotations.models import Quotation
from purchase_orders.models import PurchaseOrder
from vendors.models import Vendor


class PurgeLegacyDemoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.co = make_company("Demo")
        cls.other = make_company("Other")
        cls.user = make_user("operator")
        cls.party = Client.objects.create(company=cls.co, name="Demo client")
        cls.supplier = Vendor.objects.create(company=cls.co, name="Demo vendor")
        cls.quote = Quotation.objects.create(company=cls.co, client=cls.party, created_by=cls.user,
            document_number="QT-1", document_date=date.today(), status="ISSUED")
        cls.invoice = Invoice.objects.create(company=cls.co, client=cls.party, created_by=cls.user,
            quotation=cls.quote, document_number="INV-1", document_date=date.today(), status="ISSUED")
        cls.po = PurchaseOrder.objects.create(company=cls.co, vendor=cls.supplier, created_by=cls.user,
            document_number="PO-1", document_date=date.today(), status="DRAFT")
        cls.other_invoice = Invoice.objects.create(company=cls.other,
            client=Client.objects.create(company=cls.other, name="Other client"), created_by=cls.user,
            document_number="INV-1", document_date=date.today(), status="ISSUED")
        cls.attachment = DocumentAttachment.objects.create(company=cls.co,
            content_type=ContentType.objects.get_for_model(Invoice), object_id=cls.invoice.pk,
            document_type="INVOICE", generated_by=cls.user,
            file=f"documents/company_{cls.co.pk}/INVOICE/absent.pdf", original_filename="absent.pdf")
        cls.sequence = DocumentSequence.objects.create(company=cls.co, document_type="INVOICE",
            financial_year="2026-27", prefix="INV", last_number=17)

    def run_command(self, specs=None, do_apply=False, confirm=True, **kwargs):
        out = StringIO()
        specs = specs or [f"invoice:{self.invoice.pk}:INV-1:ISSUED",
            f"quotation:{self.quote.pk}:QT-1:ISSUED", f"po:{self.po.pk}:PO-1:DRAFT"]
        with TemporaryDirectory() as root, override_settings(MEDIA_ROOT=root):
            cli = [argument for spec in specs for argument in ("--document", spec)]
            call_command("purge_legacy_demo_documents", *cli, company_id=self.co.pk,
                company_name=kwargs.pop("company_name", self.co.name),
                apply=do_apply, confirm_test_data=confirm, stdout=out, **kwargs)
        return out.getvalue()

    def test_dry_run_does_not_change_any_data(self):
        self.assertIn("DRY RUN", self.run_command())
        self.assertEqual(Invoice.objects.count(), 2)
        self.assertTrue(DocumentAttachment.objects.filter(pk=self.attachment.pk).exists())

    def test_apply_preserves_other_tenant_master_data_and_sequence(self):
        self.assertIn("REMOVED 3", self.run_command(do_apply=True))
        self.assertFalse(Invoice.objects.filter(company=self.co).exists())
        self.assertFalse(Quotation.objects.filter(company=self.co).exists())
        self.assertFalse(PurchaseOrder.objects.filter(company=self.co).exists())
        self.assertFalse(DocumentAttachment.objects.filter(company=self.co).exists())
        self.assertTrue(Invoice.objects.filter(pk=self.other_invoice.pk).exists())
        self.assertTrue(Client.objects.filter(pk=self.party.pk).exists())
        self.assertTrue(Vendor.objects.filter(pk=self.supplier.pk).exists())
        self.sequence.refresh_from_db()
        self.assertEqual(self.sequence.last_number, 17)
        self.assertEqual(AuditEvent.objects.filter(company=self.co, event="CONFIRMED_DEMO_DOCUMENT_PURGE").count(), 1)
        self.assertIn("Already completed", self.run_command(do_apply=True))

    def test_exact_identity_and_confirmation_required(self):
        with self.assertRaises(CommandError):
            self.run_command(do_apply=True, confirm=False)
        with self.assertRaises(CommandError):
            self.run_command(company_name="Wrong", do_apply=True)
        with self.assertRaises(CommandError):
            self.run_command(specs=[f"invoice:{self.other_invoice.pk}:INV-1:ISSUED"], do_apply=True)
        self.assertEqual(Invoice.objects.count(), 2)

    def test_guard_against_new_branch_document(self):
        branch = CompanyBranch.objects.create(company=self.co, name="Branch", code="B", address="Example", state_code="37", billing_status="UNREGISTERED")
        Invoice.objects.filter(pk=self.invoice.pk).update(branch=branch)
        with self.assertRaisesMessage(CommandError, "legacy scope changed"):
            self.run_command(do_apply=True)
        self.assertEqual(Invoice.objects.count(), 2)

    def test_guard_against_deleting_quote_without_linked_invoice(self):
        with self.assertRaisesMessage(CommandError, "non-target invoice"):
            self.run_command(specs=[f"quotation:{self.quote.pk}:QT-1:ISSUED"], do_apply=True)
        self.assertTrue(Quotation.objects.filter(pk=self.quote.pk).exists())
