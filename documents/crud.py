from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Exists, F, OuterRef, Q, Sum
from django.forms.models import construct_instance
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from companies.models import Membership
from .constants import FINANCIAL_DOCUMENTS, company_documents
from .services import next_document_number, recalculate_document, record_audit, record_history
from .models import DocumentHistory, DocumentEmailLog
from django.contrib.contenttypes.models import ContentType


class StaleDraftError(ValueError):
    pass


def visible_documents(request, model, app_name):
    party_field = FINANCIAL_DOCUMENTS[app_name].party_field
    queryset = company_documents(model, party_field, request.active_company).select_related("created_by")
    if request.active_membership.role == Membership.Role.STAFF:
        queryset = queryset.filter(created_by=request.user)
    return queryset


def _with_payment_total(queryset, company):
    return queryset.annotate(payment_total=Sum("payments__amount", filter=Q(payments__company=company)))


def document_list(request, model, app_name, title, party_field, party_label):
    queryset = visible_documents(request, model, app_name).select_related(party_field)
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    overdue = app_name == "invoice" and request.GET.get("attention") == "overdue"
    if query:
        queryset = queryset.filter(Q(document_number__icontains=query) | Q(**{f"{party_field}__name__icontains": query}))
    if status in model.Status.values:
        queryset = queryset.filter(status=status)
    from companies.models import CompanyBranch
    branches = CompanyBranch.objects.filter(company=request.active_company)
    branch_options = [(str(b.pk), str(b)) for b in branches]
    branch_filter = request.GET.get("branch", "")
    if branch_filter == "legacy":
        queryset = queryset.filter(branch__isnull=True)
    elif branch_filter in dict(branch_options):
        queryset = queryset.filter(branch_id=int(branch_filter))
    else:
        branch_filter = ""
    if app_name == "invoice":
        queryset = _with_payment_total(queryset, request.active_company)
        if overdue:
            queryset = queryset.filter(status=model.Status.ISSUED, due_date__lt=timezone.localdate()).filter(
                Q(payment_total__isnull=True, grand_total__gt=0) | Q(grand_total__gt=F("payment_total"))
            )
    page = Paginator(queryset.order_by("-document_date", "-created_at", "-pk"), 10).get_page(request.GET.get("page"))
    return render(request, "documents/list.html", {
        "page_obj": page, "query": query, "status_filter": status,
        "statuses": model.Status.choices, "record_type": title,
        "branch_options": branch_options + ([("legacy", "Company-level (legacy)")] if branch_options else []), "branch_filter": branch_filter,
        "create_url": f"{app_name}_create", "detail_url": f"{app_name}_detail",
        "party_field": party_field, "party_label": party_label, "overdue": overdue,
        "can_manage": request.active_membership.role in {Membership.Role.ADMIN, Membership.Role.MANAGER},
    })


def document_form(request, model, form_class, formset_class, app_name, title, document_type, pk=None):
    creating = pk is None
    queryset = company_documents(model, FINANCIAL_DOCUMENTS[app_name].party_field, request.active_company)
    document = None if creating else get_object_or_404(queryset, pk=pk)
    role = request.active_membership.role
    if not creating:
        if role == Membership.Role.STAFF and document.created_by_id != request.user.pk:
            return HttpResponseForbidden("You can only edit documents you created.")
        if document.status != "DRAFT":
            messages.error(request, "Finalized documents are locked. Use the available status or cancellation actions instead.")
            return redirect(f"{app_name}_detail", pk=document.pk)
    initial = {}
    if creating:
        try:
            preferences = request.active_company.document_settings
        except AttributeError:
            preferences = None
        terms_field = {
            "QUOTATION": "quotation_default_terms",
            "PURCHASE_ORDER": "purchase_order_default_terms",
            "INVOICE": "invoice_default_terms",
        }.get(document_type)
        if preferences and terms_field:
            initial["terms"] = getattr(preferences, terms_field, "")
    form_kwargs = {"company": request.active_company, "initial": initial}
    if app_name == "quotation" and role == Membership.Role.STAFF:
        form_kwargs["staff_user"] = request.user
    revision = document.updated_at.isoformat() if document else None
    submitted_revision = request.POST.get("revision")
    form = form_class(request.POST or None, instance=document, **form_kwargs)
    form.configure_party_entry(FINANCIAL_DOCUMENTS[app_name].party_field)
    can_manage_party = role in {Membership.Role.ADMIN, Membership.Role.MANAGER}
    if can_manage_party:
        form.allow_party_edit()
    if creating and request.method in {"GET", "HEAD"}:
        enquiry = request.GET.get("enquiry", "")
        if "enquiry" in form.fields and enquiry.isascii() and enquiry.isdigit() and len(enquiry) < 19:
            source = form.fields["enquiry"].queryset.filter(pk=int(enquiry)).first()
            if source is not None:
                form.initial.update(
                    enquiry=source.pk, client=source.client_id,
                    subject=source.title[:form.fields["subject"].max_length],
                )
        for party in ("client", "vendor"):
            requested = request.GET.get(party, "")
            if party in form.fields and party not in form.initial and requested.isascii() and requested.isdigit() and len(requested) < 19:
                selected = form.fields[party].queryset.filter(pk=int(requested)).first()
                if selected is not None:
                    form.initial[party] = selected.pk
    formset = formset_class(request.POST or None, instance=document, form_kwargs={"company": request.active_company, "staff": role == Membership.Role.STAFF})
    stale = request.method == "POST" and not creating and submitted_revision != revision
    if stale:
        form.add_error(None, "This draft has changed. Reopen it before editing again.")
    if request.method == "POST" and not stale and form.is_valid() and formset.is_valid():
        try:
            with transaction.atomic():
                # Match the inventory posting lock order (company then financial document).
                from companies.models import Company
                Company.objects.select_for_update(no_key=True).get(pk=request.active_company.pk)
                if not creating:
                    # Serialize draft edits with finalization/deletion. Recheck the
                    # status after acquiring the row lock so a stale edit form can
                    # never overwrite a document that another request has issued.
                    document = get_object_or_404(
                        queryset.select_for_update(of=("self",)),
                        pk=pk,
                    )
                    if document.status != "DRAFT":
                        messages.error(request, "This document was finalized by another request and can no longer be edited.")
                        return redirect(f"{app_name}_detail", pk=document.pk)
                    if document.updated_at.isoformat() != submitted_revision:
                        raise StaleDraftError("This draft has changed. Reopen it before editing again.")
                    # The form was validated against the unlocked copy, so its cleaned
                    # data lives on that copy. Re-apply it to the freshly locked row;
                    # otherwise form.save() would return the row *without* the edits
                    # and silently discard every header change (client, place of
                    # supply, subject, dates, terms, notes).
                    construct_instance(form, document, form._meta.fields, form._meta.exclude)
                    form.instance = document
                    formset.instance = document

                obj = form.save(commit=False)
                party = form.attach_manual_party(obj)
                if party:
                    record_audit(company=request.active_company, actor=request.user, event=f"{form.party_field.upper()}_CREATED",
                                 obj=party, description=f"{form.party_field.capitalize()} created from a document draft.",
                                 request=request)
                if creating:
                    obj.company = request.active_company
                    obj.created_by = request.user
                    obj.document_number = next_document_number(request.active_company, document_type, obj.document_date)
                else:
                    obj.updated_by = request.user
                from .branches import update_branch_snapshot
                update_branch_snapshot(obj, creating=creating)
                obj.save()
                formset.instance = obj
                # A product chosen while Inventory was enabled must not become a new link after deactivation.
                from inventory.permissions import enabled
                for item_form in formset.forms:
                    item_data = getattr(item_form, 'cleaned_data', {}) or {}
                    selected = item_data.get('product')
                    if selected and not item_data.get('DELETE'):
                        from inventory.models import Product
                        fresh = Product.objects.filter(pk=selected.pk, company=request.active_company).first()
                        old_id = item_form.initial.get('product')
                        if fresh is None or fresh.base_unit_id != selected.base_unit_id or (not (fresh.is_active and enabled(request.active_company)) and old_id != selected.pk):
                            raise ValidationError('Inventory product changed or became unavailable. Reopen the draft.')
                formset.save()
                recalculate_document(obj, obj.items.all())
                record_history(obj, request.user, "CREATED" if creating else "UPDATED", f"{obj.document_number} {'created' if creating else 'updated'}")
        except StaleDraftError as exc:
            stale = True
            form.add_error(None, str(exc))
        except ValidationError as exc:
            form.add_error(None, " ".join(exc.messages))
        except ValueError as exc:
            form.add_error(None, str(exc))
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", "")
            if constraint != f"unique_{form.party_field}_gstin_per_company":
                raise
            form.add_error("manual_party_gstin", "This GSTIN was just saved. Reopen the draft and select the existing record.")
        else:
            messages.success(request, f"{title} {obj.document_number} saved as a draft.")
            return redirect(f"{app_name}_detail", pk=obj.pk)
    return render(request, "documents/form.html", {
        "form": form, "formset": formset, "record_type": title, "can_manage_party": can_manage_party,
        "is_create": creating, "cancel_url": f"{app_name}_list", "revision": submitted_revision if stale else revision,
    }, status=409 if stale else 200)


def document_detail(request, model, app_name, title, pk):
    queryset = visible_documents(request, model, app_name).select_related("company")
    if app_name == "invoice":
        from payments.models import InvoicePayment
        payments = InvoicePayment.objects.filter(invoice_id=OuterRef("pk"), company=request.active_company)
        queryset = _with_payment_total(queryset, request.active_company).annotate(has_payments=Exists(payments))
    document = get_object_or_404(queryset, pk=pk)
    can_manage = request.active_membership.role in {Membership.Role.ADMIN, Membership.Role.MANAGER}
    content_type = ContentType.objects.get_for_model(document.__class__)
    history = DocumentHistory.objects.filter(company=document.company, content_type=content_type, object_id=document.pk).select_related("actor")
    party = getattr(document, "client", None) or getattr(document, "vendor", None)
    emails = DocumentEmailLog.objects.filter(company=document.company, content_type=content_type, object_id=document.pk).select_related("sent_by")
    return render(request, "documents/detail.html", {
        "document": document, "record_type": title, "app_name": app_name,
        "can_manage": can_manage, "is_staff_owner": document.created_by_id == request.user.pk,
        "quotation_expired": app_name == "quotation" and document.valid_until and document.valid_until < timezone.localdate(),
        "history": _detail_page(request, history, "history_page"),
        "party": party,
        "emails": _detail_page(request, emails, "email_page"),
        "document_payments": _detail_page(
            request, document.payments.filter(company=request.active_company).select_related("received_by"), "payment_page"
        ) if app_name == "invoice" else None,
    })


def _detail_page(request, queryset, page_name):
    page = Paginator(queryset, 25).get_page(request.GET.get(page_name))
    for label, number in (
        ("previous_query", page.previous_page_number() if page.has_previous() else None),
        ("next_query", page.next_page_number() if page.has_next() else None),
    ):
        if number is not None:
            query = request.GET.copy()
            query[page_name] = str(number)
            setattr(page, label, query.urlencode())
    return page
