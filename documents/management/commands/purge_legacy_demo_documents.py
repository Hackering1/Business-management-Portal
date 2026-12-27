"""Operator-only removal of explicitly confirmed pre-branch demo records.

No web endpoint; dry run by default. Intentionally cannot remove any actual PDF,
branch document, paid invoice or stock-linked document. Audit and sequences survive.
"""
from hashlib import sha256

from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models.deletion import ProtectedError

from companies.models import Company
from documents.models import AuditEvent, DocumentAttachment, DocumentEmailLog, DocumentHistory
from documents.pdf_storage import DATABASE_PREFIX
from inventory.operational_models import StockLine
from invoices.models import Invoice
from payments.models import InvoicePayment
from purchase_orders.models import PurchaseOrder
from quotations.models import Quotation

MODELS = {"invoice": Invoice, "quotation": Quotation, "po": PurchaseOrder}
ORDER = ("invoice", "po", "quotation")
EVENT = "CONFIRMED_DEMO_DOCUMENT_PURGE"


class Command(BaseCommand):
    help = "Dry-run or remove specifically named pre-branch test documents with unavailable PDFs."

    def add_arguments(self, parser):
        parser.add_argument("--company-id", type=int, required=True)
        parser.add_argument("--company-name", required=True)
        parser.add_argument("--document", action="append", required=True,
                            help="kind:pk:document-number:status (repeat for every approved document)")
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--confirm-test-data", action="store_true")

    @transaction.atomic
    def handle(self, *args, **opts):
        apply = opts["apply"]
        if apply and not opts["confirm_test_data"]:
            raise CommandError("--apply requires --confirm-test-data.")
        try:
            company = Company.objects.select_for_update().get(pk=opts["company_id"], name=opts["company_name"])
        except Company.DoesNotExist as exc:
            raise CommandError("Exact company ID/name pair does not match.") from exc
        expected = {}
        for spec in opts["document"]:
            try:
                kind, pk, number, status = spec.split(":")
                pk = int(pk)
                if kind not in MODELS or pk < 1 or not number or (kind, pk) in expected:
                    raise ValueError
                if status not in MODELS[kind].Status.values:
                    raise ValueError
            except ValueError as exc:
                raise CommandError("Use unique kind:pk:document-number:status specifications.") from exc
            expected[kind, pk] = (number, status)
        digest = sha256(("|".join(sorted(opts["document"]))).encode()).hexdigest()
        marker = AuditEvent.objects.filter(company=company, event=EVENT, object_id=digest)
        found = {}
        missing = []
        for (kind, pk), (number, status) in expected.items():
            doc = MODELS[kind].objects.select_for_update().filter(company=company, pk=pk).first()
            if doc is None:
                missing.append((kind, pk))
                continue
            if doc.document_number != number or doc.status != status or doc.branch_id or doc.branch_snapshot:
                raise CommandError("Record identity, status or legacy scope changed; no records removed.")
            found[kind, pk] = doc
        if missing:
            if not found and marker.exists():
                self.stdout.write("Already completed: exact confirmed batch was previously removed.")
                return
            raise CommandError("One or more specified records are missing; no records removed.")
        invoice_ids = [pk for (kind, pk) in found if kind == "invoice"]
        quotation_ids = [pk for (kind, pk) in found if kind == "quotation"]
        po_ids = [pk for (kind, pk) in found if kind == "po"]
        if InvoicePayment.objects.filter(invoice_id__in=invoice_ids).exists():
            raise CommandError("Payment references found; no records removed.")
        if Invoice.objects.filter(quotation_id__in=quotation_ids).exclude(pk__in=invoice_ids).exists():
            raise CommandError("Quotation linked to a non-target invoice; no records removed.")
        if StockLine.objects.filter(invoice_item__invoice_id__in=invoice_ids).exists() or StockLine.objects.filter(po_item__purchase_order_id__in=po_ids).exists():
            raise CommandError("Stock references found; no records removed.")
        related = []
        for (kind, pk), doc in found.items():
            ct = ContentType.objects.get_for_model(MODELS[kind])
            key = {"content_type": ct, "object_id": pk}
            for relation in (DocumentAttachment, DocumentHistory, DocumentEmailLog):
                if relation.objects.filter(**key).exclude(company=company).exists():
                    raise CommandError("Cross-company generic document relation detected.")
            attachments = DocumentAttachment.objects.select_for_update().filter(company=company, **key)
            logs = DocumentEmailLog.objects.select_for_update().filter(company=company, **key)
            # An externally submitted document needs separate accounting review.
            if logs.exclude(status=DocumentEmailLog.Status.FAILED).exists():
                raise CommandError("Document has email submission history; no records removed.")
            for item in attachments:
                name = item.file.name
                if not name or name.startswith(DATABASE_PREFIX) or not name.startswith(f"documents/company_{company.pk}/"):
                    raise CommandError("Unexpected PDF reference; no records removed.")
                if item.file.storage.exists(name):
                    raise CommandError("Original PDF exists; this command refuses to remove it.")
            self.stdout.write(f"{kind} {doc.document_number} {doc.status}: {attachments.count()} missing PDF reference(s)")
            related.append((attachments, logs, DocumentHistory.objects.filter(company=company, **key)))
        self.stdout.write(f"Validated {len(found)} pre-branch test documents. Products, warehouses, stock, clients, vendors, sequences and audit history unchanged.")
        if not apply:
            self.stdout.write("DRY RUN: no changes.")
            return
        for attachments, logs, history in related:
            attachments.delete()
            logs.delete()
            history.delete()
        try:
            for kind in ORDER:
                for (k, pk), doc in found.items():
                    if k == kind:
                        doc.delete()
        except ProtectedError as exc:
            raise CommandError("Protected document dependency; transaction rolled back.") from exc
        AuditEvent.objects.create(company=company, event=EVENT, object_id=digest,
                                  object_type="Confirmed test document batch",
                                  description=f"Removed {len(found)} confirmed legacy test documents and missing PDF references; preserved sequences and stock.")
        self.stdout.write(self.style.SUCCESS(f"REMOVED {len(found)} confirmed legacy documents."))
