from datetime import date
from io import StringIO
from tempfile import TemporaryDirectory

from django.contrib.contenttypes.models import ContentType
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from clients.models import Client
from companies.models import Membership
from core.testing import make_company, make_user, join, login
from invoices.models import Invoice
from .models import DocumentAttachment, DocumentPDFBlob
from .pdf_storage import DATABASE_PREFIX
from .services import store_document_pdf


class DurablePDFTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Durable PDF")
        cls.user = make_user("pdf-owner")
        cls.membership = join(cls.user, cls.company, Membership.Role.ADMIN)
        client = Client.objects.create(company=cls.company, name="Customer")
        cls.document = Invoice.objects.create(
            company=cls.company, client=client, created_by=cls.user,
            document_number="INV-DURABLE", document_date=date.today(), status="ISSUED",
        )

    def test_new_pdf_survives_replaced_media_directory_and_is_private(self):
        data = b"%PDF-1.4\noriginal snapshot\n%%EOF"
        with TemporaryDirectory() as first, TemporaryDirectory() as replacement:
            with override_settings(MEDIA_ROOT=first):
                attachment = store_document_pdf(self.document, self.user, "INVOICE", data)
                self.assertTrue(attachment.file.name.startswith(DATABASE_PREFIX))
                self.assertFalse(default_storage.exists(attachment.file.name))
            with override_settings(MEDIA_ROOT=replacement):
                attachment.refresh_from_db()
                with attachment.file.open("rb") as pdf:
                    self.assertEqual(pdf.read(), data)
                self.assertEqual(DocumentPDFBlob.objects.get(name=attachment.file.name).content, data)
                http = login(self.user, self.membership)
                url = reverse("document_inline_pdf", args=["invoice", self.document.pk])
                result = http.get(url)
                self.assertEqual(result.status_code, 200)
                self.assertEqual(b"".join(result.streaming_content), data)
                self.assertEqual(http.get("/media/" + attachment.file.name).status_code, 404)
                outsider = make_user("pdf-outsider")
                other = login(outsider, join(outsider, make_company("Other"), Membership.Role.ADMIN))
                self.assertEqual(other.get(url).status_code, 404)
                out = StringIO()
                call_command("check_document_storage", stdout=out)
                self.assertIn("Missing PDFs: 0. Unreferenced PDFs: 0.", out.getvalue())

    def test_legacy_original_is_read_if_available_and_not_fabricated_if_missing(self):
        name = "documents/company_1/INVOICE/legacy-original.pdf"
        data = b"%PDF-1.4\nlegacy original\n%%EOF"
        with TemporaryDirectory() as first, TemporaryDirectory() as replacement:
            with override_settings(MEDIA_ROOT=first):
                saved = default_storage.save(name, ContentFile(data))
                DocumentAttachment.objects.create(company=self.company, generated_by=self.user,
                    content_type=ContentType.objects.get_for_model(Invoice), object_id=self.document.pk,
                    document_type="INVOICE", file=saved, original_filename="original.pdf")
                http = login(self.user, self.membership)
                url = reverse("document_inline_pdf", args=["invoice", self.document.pk])
                self.assertEqual(b"".join(http.get(url).streaming_content), data)
            with override_settings(MEDIA_ROOT=replacement):
                result = http.get(url)
                self.assertEqual(result.status_code, 404)
                self.assertContains(result, "original issued PDF is unavailable", status_code=404)
                self.assertFalse(DocumentPDFBlob.objects.exists())
                self.assertEqual(DocumentAttachment.objects.count(), 1)

    def test_issue_rollback_leaves_no_blob_or_attachment(self):
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                store_document_pdf(self.document, self.user, "INVOICE", b"%PDF-1.4\nrollback")
                self.assertEqual(DocumentPDFBlob.objects.count(), 1)
                raise RuntimeError("simulate failed issuance")
        self.assertFalse(DocumentAttachment.objects.exists())
        self.assertFalse(DocumentPDFBlob.objects.exists())
