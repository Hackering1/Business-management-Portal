"""Durable, private storage for immutable generated PDF bytes.

Legacy names still resolve through the configured media storage. New PDFs are
stored in PostgreSQL, which survives replacement of a Render web instance.
"""
from django.apps import apps
from django.core.files.base import ContentFile
from django.core.files.storage import Storage, default_storage
from django.utils.deconstruct import deconstructible

DATABASE_PREFIX = "documents-db/"
MAX_PDF_BYTES = 25 * 1024 * 1024


@deconstructible
class DocumentPDFStorage(Storage):
    @staticmethod
    def _records():
        return apps.get_model("documents", "DocumentPDFBlob").objects

    def _owned(self, name):
        try:
            owner = int(name.split("/")[1])
        except (IndexError, ValueError):
            raise FileNotFoundError("Invalid document storage reference.")
        return self._records().filter(company_id=owner, name=name)

    def _open(self, name, mode="rb"):
        if not name.startswith(DATABASE_PREFIX):
            return default_storage.open(name, mode)
        if mode not in ("r", "rb"):
            raise ValueError("Issued PDFs are read-only.")
        content = self._owned(name).values_list("content", flat=True).first()
        if content is None:
            raise FileNotFoundError("Stored PDF is unavailable.")
        return ContentFile(bytes(content), name=name)

    def _save(self, name, content):
        if not name.startswith(DATABASE_PREFIX):
            raise ValueError("New PDFs must use database storage.")
        try:
            company_id = int(name.split("/")[1])
        except (IndexError, ValueError) as exc:
            raise ValueError("Invalid document storage reference.") from exc
        content.seek(0)
        data = content.read(MAX_PDF_BYTES + 1)
        if len(data) > MAX_PDF_BYTES:
            raise ValueError("Generated PDF exceeds the 25 MB storage limit.")
        if not data.startswith(b"%PDF-"):
            raise ValueError("Document attachment is not a PDF.")
        self._records().create(company_id=company_id, name=name, content=data)
        return name

    def exists(self, name):
        if not name.startswith(DATABASE_PREFIX):
            return default_storage.exists(name)
        return self._owned(name).exists()

    def size(self, name):
        with self.open(name) as pdf:
            return pdf.size

    def delete(self, name):
        if name.startswith(DATABASE_PREFIX):
            self._owned(name).delete()
        else:
            default_storage.delete(name)
