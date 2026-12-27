from pathlib import PurePosixPath

from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from documents.models import DocumentAttachment, DocumentPDFBlob


class Command(BaseCommand):
    help = "Compare database PDF references with document storage without modifying either."

    def handle(self, *args, **options):
        referenced = set(
            DocumentAttachment.objects.exclude(file="").values_list("file", flat=True).iterator()
        )
        stored = set(self._pdfs("documents")) | set(DocumentPDFBlob.objects.values_list("name", flat=True).iterator())
        missing = referenced - stored
        orphaned = stored - referenced
        self.stdout.write(f"PDF references: {len(referenced)}. Stored PDFs: {len(stored)}.")
        self.stdout.write(f"Missing PDFs: {len(missing)}. Unreferenced PDFs: {len(orphaned)}.")
        if missing or orphaned:
            raise CommandError("Document storage needs reconciliation. No records or files were modified.")

    def _pdfs(self, root):
        try:
            folders, files = default_storage.listdir(root)
        except FileNotFoundError:
            return
        directory = PurePosixPath(root)
        for filename in files:
            if filename.lower().endswith(".pdf"):
                yield str(directory / filename)
        for folder in folders:
            yield from self._pdfs(str(directory / folder))
