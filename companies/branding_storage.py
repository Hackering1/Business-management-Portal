from pathlib import Path
from uuid import uuid4

from django.apps import apps
from django.core.files.base import ContentFile
from django.core.files.storage import Storage, default_storage
from django.utils.deconstruct import deconstructible

DATABASE_PREFIX = "branding-db/"


def branding_upload_name(instance, filename):
    company_id = instance.company_id if hasattr(instance, "company_id") else instance.pk
    if not company_id:
        raise ValueError("Create the company before uploading branding.")
    # The settings forms normalize each upload to a PNG.
    return f"{DATABASE_PREFIX}{company_id}/{uuid4().hex}.png"


@deconstructible
class BrandingStorage(Storage):
    """Store company branding in PostgreSQL with read access to older uploads."""

    @staticmethod
    def _records():
        return apps.get_model("companies", "CompanyBrandingFile").objects

    def _open(self, name, mode="rb"):
        if not name.startswith(DATABASE_PREFIX):
            return default_storage.open(name, mode)
        data = self._records().filter(name=name).values_list("content", flat=True).first()
        if data is None:
            raise FileNotFoundError("Company branding file is unavailable.")
        return ContentFile(bytes(data), name=name)

    def _save(self, name, content):
        owner = name.split("/")[1]
        data = content.read(5 * 1024 * 1024 + 1)
        if len(data) > 5 * 1024 * 1024:
            raise ValueError("Company branding image must be 5 MB or smaller.")
        self._records().create(name=name, company_id=owner, content=data)
        return name

    def exists(self, name):
        if not name.startswith(DATABASE_PREFIX):
            return default_storage.exists(name)
        return self._records().filter(name=name).exists()

    def size(self, name):
        with self.open(name) as file:
            return file.size

    def delete(self, name):
        if name.startswith(DATABASE_PREFIX):
            self._records().filter(name=name).delete()
        else:
            default_storage.delete(name)


def promote_branding(field):
    """Copy a legacy image if its original upload is still available."""
    if not field or not field._committed or field.name.startswith(DATABASE_PREFIX):
        return
    try:
        with field.storage.open(field.name) as original:
            field.save(Path(field.name).name, original, save=False)
    except FileNotFoundError:
        return
