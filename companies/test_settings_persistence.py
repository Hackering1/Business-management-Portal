from io import BytesIO
from tempfile import TemporaryDirectory

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from core.testing import PASSWORD, join, login, make_company, make_user

from .models import CompanyBrandingFile, CompanyDocumentSettings, Membership


def png_upload(name):
    data = BytesIO()
    Image.new("RGB", (30, 20), "blue").save(data, format="PNG")
    return SimpleUploadedFile(name, data.getvalue(), "image/png")


class CompanySettingsPersistenceTests(TestCase):
    def setUp(self):
        self.company = make_company("Persistence workspace")
        self.admin = make_user("persistence-admin")
        self.membership = join(self.admin, self.company, Membership.Role.ADMIN)
        self.http = login(self.admin, self.membership)
        self.settings_url = reverse("company_settings")
        self.data = {
            "name": self.company.name, "state_code": self.company.state_code,
            "quotation_prefix": "QUOTE", "invoice_prefix": "INV", "purchase_order_prefix": "PO",
            "number_padding": 6, "template_style": "STANDARD", "accent_color": "#305684",
            "show_logo": "on", "show_hsn_sac": "on", "show_gst_breakdown": "on",
            "bank_name": "Saved Bank", "footer_text": "Saved footer",
        }

    def test_settings_and_images_survive_new_session_and_missing_old_media(self):
        with TemporaryDirectory() as old_media, override_settings(MEDIA_ROOT=old_media):
            self.assertRedirects(self.http.post(self.settings_url, {
                **self.data, "logo": png_upload("logo.png"),
                "quotation_signature": png_upload("signature.png"),
                "quotation_watermark": png_upload("watermark.png"),
                "quotation_seal": png_upload("seal.png"),
            }), self.settings_url)
        self.assertEqual(CompanyBrandingFile.objects.filter(company=self.company).count(), 4)
        self.http.post(reverse("logout"))
        with TemporaryDirectory() as new_media, override_settings(MEDIA_ROOT=new_media):
            response = self.http.post(reverse("login"), {"username": self.admin.username, "password": PASSWORD})
            self.assertRedirects(response, reverse("dashboard"))
            response = self.http.get(self.settings_url)
            for value in ("Saved footer", "Saved Bank", "QUOTE"):
                self.assertContains(response, value)
            logo = self.http.get(reverse("company_workspace_logo", args=[self.company.pk]))
            self.assertTrue(b"".join(logo.streaming_content).startswith(b"\x89PNG"))
            prefs = CompanyDocumentSettings.objects.get(company=self.company)
            for field in (prefs.quotation_signature, prefs.quotation_seal, prefs.quotation_watermark):
                with field.open("rb") as stream:
                    self.assertEqual(stream.read(4), b"\x89PNG")

    def test_saving_settings_copies_an_available_legacy_logo(self):
        with TemporaryDirectory() as legacy_media, override_settings(MEDIA_ROOT=legacy_media):
            saved_name = default_storage.save("company_logos/legacy.png", ContentFile(png_upload("old.png").read()))
            self.company.logo = saved_name
            self.company.save(update_fields=["logo"])
            self.assertRedirects(self.http.post(self.settings_url, self.data), self.settings_url)
        self.company.refresh_from_db()
        self.assertNotEqual(self.company.logo.name, saved_name)
        with self.company.logo.open("rb") as stream:
            self.assertEqual(stream.read(4), b"\x89PNG")
