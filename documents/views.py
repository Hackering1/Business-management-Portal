from django.apps import apps
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.core.exceptions import ValidationError
from django.contrib.contenttypes.models import ContentType
from django.http import FileResponse, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe
from companies.decorators import company_required
from companies.models import CompanyEmailSender, Membership
from .constants import FINANCIAL_DOCUMENTS, company_documents
from .crud import visible_documents
from .models import DocumentHistory, DocumentAttachment, DocumentEmailLog
from .pdf import build_document_pdf
from .services import cleanup_failed_pdf


def _financial_queryset(policy, company):
    return company_documents(apps.get_model(policy.model_label), policy.party_field, company)


def staff_can_access(document, user):
    return document.created_by_id == user.pk


def document_history(document):
    content_type = ContentType.objects.get_for_model(document.__class__)
    return DocumentHistory.objects.filter(company=document.company, content_type=content_type, object_id=document.pk).select_related("actor")


@company_required
@require_safe
def document_center(request):
    registers = []
    recent = []
    for slug, label, icon in (
        ("quotation", "Quotations", "file-earmark-text"),
        ("purchase_order", "Purchase orders", "bag-check"),
        ("invoice", "Invoices", "receipt"),
    ):
        policy = FINANCIAL_DOCUMENTS[slug]
        queryset = visible_documents(request, apps.get_model(policy.model_label), slug)
        registers.append({
            "label": label,
            "icon": icon,
            "count": queryset.count(),
            "register_href": reverse(f"{slug}_list"),
            "create_href": reverse(f"{slug}_create"),
        })
        for item in queryset.select_related(policy.party_field).order_by("-updated_at", "-pk")[:8]:
            recent.append({
                "label": label,
                "record": item,
                "party": getattr(item, policy.party_field),
                "href": reverse(f"{slug}_detail", args=[item.pk]),
            })
    recent.sort(key=lambda item: item["record"].updated_at, reverse=True)
    return render(request, "documents/center.html", {"registers": registers, "recent": recent[:8]})


@company_required
def document_preview(request, app_name, pk):
    policy = FINANCIAL_DOCUMENTS.get(app_name)
    if policy is None:
        return HttpResponse("Not found", status=404)
    document = get_object_or_404(
        _financial_queryset(policy, request.active_company).select_related("company", "created_by", policy.party_field),
        pk=pk,
    )
    if request.active_membership.role == Membership.Role.STAFF and not staff_can_access(document, request.user):
        return HttpResponseForbidden("You do not have access to this document.")
    return render(request, "documents/preview.html", {"document": document, "app_name": app_name, "history": document_history(document)})


@company_required
@require_POST
@never_cache
def document_download(request, app_name, pk):
    return _document_pdf_response(request, app_name, pk, as_attachment=True)


@company_required
@require_safe
@never_cache
def document_inline_pdf(request, app_name, pk):
    return _document_pdf_response(request, app_name, pk, as_attachment=False)


def _document_pdf_response(request, app_name, pk, *, as_attachment):
    policy = FINANCIAL_DOCUMENTS.get(app_name)
    if policy is None:
        return HttpResponse("Not found", status=404)
    document = get_object_or_404(_financial_queryset(policy, request.active_company), pk=pk)
    if request.active_membership.role == Membership.Role.STAFF and not staff_can_access(document, request.user):
        return HttpResponseForbidden("You do not have access to this document.")
    if document.status == "DRAFT" and document.branch_id:
        from .branches import ensure_branch_issuable
        try:
            ensure_branch_issuable(document)
        except ValueError as exc:
            return HttpResponse(str(exc), status=400)
    content_type = ContentType.objects.get_for_model(document.__class__)
    attachment = DocumentAttachment.objects.filter(
        company=request.active_company, content_type=content_type, object_id=document.pk
    ).first() if document.status != "DRAFT" else None
    if attachment:
        try:
            return FileResponse(
                attachment.file.open("rb"), as_attachment=as_attachment, filename=attachment.original_filename,
                content_type="application/pdf",
            )
        except (OSError, ValueError):
            return HttpResponse("The original issued PDF is unavailable. The saved commercial record remains accessible in Print view. Contact your administrator to recover the original PDF.", status=404)
    elif document.status != "DRAFT":
        return HttpResponse("The finalized document PDF is unavailable. Contact your administrator.", status=404)
    else:
        pdf_bytes = build_document_pdf(document, app_name)
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    filename = document.document_number.replace("/", "-") + ".pdf"
    response["Content-Disposition"] = content_disposition_header(as_attachment, filename)
    return response


@company_required
@require_POST
def document_finalize(request, app_name, pk):
    if request.active_membership.role not in {Membership.Role.ADMIN, Membership.Role.MANAGER}:
        return HttpResponseForbidden("Only a Company Admin or Manager can finalize documents.")
    policy = FINANCIAL_DOCUMENTS.get(app_name)
    if policy is None:
        return HttpResponse("Not found", status=404)
    from .services import record_history, recalculate_document
    with cleanup_failed_pdf() as store, transaction.atomic():
        from companies.models import Company
        Company.objects.select_for_update(no_key=True).get(pk=request.active_company.pk)
        queryset = _financial_queryset(policy, request.active_company)
        document = get_object_or_404(queryset.select_for_update(of=("self",)), pk=pk)
        if document.status != "DRAFT":
            messages.error(request, "Only draft documents can be finalized.")
            return redirect(f"{app_name}_detail", pk=document.pk)
        items = list(document.items.all())
        if not items:
            messages.error(request, "Add at least one line item before finalizing this document.")
            return redirect(f"{app_name}_edit", pk=document.pk)
        try:
            from .branches import ensure_branch_issuable
            ensure_branch_issuable(document)
            for item in items:
                if getattr(item,'product_id',None) and (item.product.company_id != document.company_id or item.unit != item.product.base_unit.code):
                    raise ValueError('Inventory product company or base unit mismatch; correct the draft before finalization.')
            recalculate_document(document, items)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect(f"{app_name}_edit", pk=document.pk)
        document.status = "ISSUED"
        document.finalized_at = timezone.now()
        document.updated_by = request.user
        document.save(update_fields=["status", "finalized_at", "updated_by", "updated_at"])
        pdf_bytes = build_document_pdf(document, app_name)
        store(document, request.user, policy.document_type, pdf_bytes)
        record_history(document, request.user, "FINALIZED", f"{document.document_number} issued")
    messages.success(request, f"{document.document_number} has been finalized.")
    return redirect(f"{app_name}_detail", pk=document.pk)


@company_required
@require_POST
def document_duplicate(request, app_name, pk):
    from datetime import timedelta
    from .services import next_document_number, recalculate_document, record_history
    policy = FINANCIAL_DOCUMENTS.get(app_name)
    if policy is None:
        return HttpResponse("Not found", status=404)
    model = apps.get_model(policy.model_label)
    try:
        with transaction.atomic():
            from companies.models import Company
            Company.objects.select_for_update(no_key=True).get(pk=request.active_company.pk)
            queryset = _financial_queryset(policy, request.active_company)
            source = get_object_or_404(queryset.select_for_update(of=("self",)), pk=pk)
            if request.active_membership.role == Membership.Role.STAFF and source.created_by_id != request.user.pk:
                return HttpResponseForbidden("You can only duplicate documents you created.")
            duplicate = model()
            excluded = {"id", "document_number", "document_date", "status", "created_at", "updated_at", "created_by", "updated_by", "finalized_at"}
            if app_name == "invoice":
                # A quotation can be the source of only one invoice. A duplicate is
                # a new independent draft, not a second conversion of that quotation.
                excluded.add("quotation")
            for field in model._meta.concrete_fields:
                if field.primary_key or field.auto_created or field.name in excluded:
                    continue
                setattr(duplicate, field.attname, getattr(source, field.attname))
            duplicate.document_number = next_document_number(request.active_company, policy.document_type, timezone.localdate())
            duplicate.document_date = timezone.localdate()
            for date_field in ("valid_until", "expected_delivery_date", "due_date"):
                source_date = getattr(source, date_field, None)
                if source_date:
                    remaining_days = max(0, (source_date - source.document_date).days)
                    setattr(duplicate, date_field, duplicate.document_date + timedelta(days=remaining_days))
            duplicate.status = "DRAFT"
            duplicate.created_by = request.user
            duplicate.updated_by = None
            duplicate.finalized_at = None
            from .branches import update_branch_snapshot
            update_branch_snapshot(duplicate, creating=True)
            duplicate.save()
            relation = source._meta.get_field("items")
            item_model = relation.related_model
            parent_field = relation.field.name
            for source_item in source.items.all():
                item = item_model()
                for field in item_model._meta.concrete_fields:
                    if field.primary_key or field.auto_created or field.name == parent_field:
                        continue
                    setattr(item, field.attname, getattr(source_item, field.attname))
                setattr(item, parent_field, duplicate)
                item.save()
            recalculate_document(duplicate, duplicate.items.all())
            record_history(duplicate, request.user, "DUPLICATED", f"Created from {source.document_number}")
    except (ValueError, ValidationError) as exc:
        messages.error(request, "; ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc))
        return redirect(f"{app_name}_detail", pk=source.pk)
    messages.success(request, f"Created draft copy {duplicate.document_number}.")
    return redirect(f"{app_name}_detail", pk=duplicate.pk)

@company_required
def document_email(request, app_name, pk):
    from .forms import DocumentEmailForm
    from .emailing import send_financial_document_email
    policy = FINANCIAL_DOCUMENTS.get(app_name)
    if policy is None:
        return HttpResponse("Not found", status=404)
    if request.active_membership.role not in {Membership.Role.ADMIN, Membership.Role.MANAGER}:
        return HttpResponseForbidden("Only a Company Admin or Manager can email financial documents.")
    document = get_object_or_404(
        _financial_queryset(policy, request.active_company).select_related("company", policy.party_field),
        pk=pk,
    )
    if request.method != "POST" and document.status not in policy.email_statuses:
        messages.error(request, "This document status does not allow email delivery.")
        return redirect(f"{app_name}_detail", pk=pk)
    party = getattr(document, policy.party_field)
    default_email = getattr(party, "email", "") or ""
    form = DocumentEmailForm(request.POST or None, initial={
        "recipient": default_email,
        "subject": f"{policy.document_type.replace('_', ' ').title()} {document.document_number}",
        "body": f"Please find attached {policy.document_type.replace('_', ' ').lower()} {document.document_number}.\n\nRegards,\n{document.company.name}",
    })
    if request.method == "POST" and form.is_valid():
        try:
            log = send_financial_document_email(document, app_name, request.user,
                form.cleaned_data["recipient"], form.cleaned_data["subject"],
                form.cleaned_data["body"], form.cleaned_data["cc"],
                submission_key=form.cleaned_data["submission_key"])
        except ValueError as exc:
            form.add_error(None, str(exc))
        else:
            if log.status == DocumentEmailLog.Status.SENT:
                messages.success(request, f"Email submitted to {log.recipient}.")
            elif log.status == DocumentEmailLog.Status.PENDING:
                messages.info(request, "This submission is pending. Check email history before sending again.")
            else:
                messages.error(request, log.error_message)
            return redirect(f"{app_name}_detail", pk=pk)
    configured_sender = CompanyEmailSender.objects.filter(company_id=document.company_id).values_list("sender_email", flat=True).first()
    return render(request, "documents/email_form.html", {
        "form": form, "document": document, "app_name": app_name,
        "sender_email": configured_sender or settings.DEFAULT_FROM_EMAIL,
    })
