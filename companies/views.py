import logging
import secrets
from django.conf import settings
from django.core.paginator import Paginator
from django.contrib import messages
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Count, OuterRef, Q, Subquery
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST, require_safe, require_http_methods
from django.views.decorators.debug import sensitive_post_parameters
from .constants import WORKSPACE_SIGNIN_COMPANY
from .models import Company, Membership
from .forms import CompanyCreateForm, CompanySelectForm, MembershipInviteForm, MembershipRoleForm, CompanyAdminPasswordForm

User = get_user_model()
logger = logging.getLogger(__name__)


def _get_or_create_invited_user(email, full_name, username_prefix):
    user = User.objects.filter(email__iexact=email).first()
    if user is not None:
        return user, False
    try:
        with transaction.atomic():
            return User.objects.create_user(
                username=f"{username_prefix}-{secrets.token_hex(16)}",
                email=email,
                full_name=full_name,
                password=secrets.token_urlsafe(48),
                is_active=True,
            ), True
    except IntegrityError:
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            raise
        return user, False


def _send_user_password_setup(user, request):
    """Send the standard single-use Django password-reset link for a new admin."""
    try:
        reset_form = PasswordResetForm({"email": user.email})
        if reset_form.is_valid():
            reset_form.save(
                request=request,
                use_https=request.is_secure(),
                from_email=settings.DEFAULT_FROM_EMAIL,
                subject_template_name="registration/password_reset_subject.txt",
                email_template_name="registration/password_reset_email.txt",
            )
    except Exception as exc:
        # Never fail the company-creation request after the transaction commits.
        logger.warning("Password setup email for user %s raised %s.", user.pk, type(exc).__name__)

def _notify_added_to_company(user, membership):
    """Tell an existing user that a company administrator added them to a company."""
    try:
        send_mail(
            subject=f"You were added to {membership.company.name} on BizSuite",
            message=(f"A company administrator added your account to {membership.company.name} as "
                     f"{membership.get_role_display()}.\n\nIf you did not expect this, contact the "
                     "administrator of that company or your platform administrator."),
            from_email=settings.DEFAULT_FROM_EMAIL, recipient_list=[user.email], fail_silently=False,
        )
    except Exception as exc:
        logger.warning("Company invitation notice for user %s raised %s.", user.pk, type(exc).__name__)


@login_required
def select_company(request):
    if request.user.is_platform_admin:
        return redirect("company_admin_list")
    active_membership = request.active_membership
    initial = {"membership": active_membership.pk} if active_membership else None
    form = CompanySelectForm(request.POST if request.method == "POST" else None, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        membership = form.cleaned_data["membership"]
        request.session["active_membership_id"] = membership.pk
        return redirect("dashboard")
    return render(request, "companies/select.html", {
        "form": form,
        "has_workspaces": form.fields["membership"].queryset.exists(),
    })

def platform_admin_required(view):
    @login_required
    def wrapped(request, *args, **kwargs):
        if not request.user.is_platform_admin:
            from django.http import HttpResponseForbidden
            return HttpResponseForbidden("Platform administrator access is required.")
        return view(request, *args, **kwargs)
    from functools import wraps
    return wraps(view)(wrapped)

def render_platform(request, template, context):
    from django.contrib import admin
    if admin.site.has_permission(request):
        context = {**admin.site.each_context(request), **context,
                   "platform_base": "admin/platform_base.html"}
    else:
        context = {**context, "platform_base": "base.html"}
    return render(request, template, context)


def _company_metrics(companies):
    return companies.aggregate(
        total=Count("pk"),
        active=Count("pk", filter=Q(status=Company.Status.ACTIVE)),
        pending=Count("pk", filter=Q(status=Company.Status.PENDING)),
        suspended=Count("pk", filter=Q(status=Company.Status.SUSPENDED)),
    )


@platform_admin_required
@require_safe
def platform_workspace_access(request):
    administrator = Membership.objects.filter(
        company=OuterRef("pk"), role=Membership.Role.ADMIN, is_active=True,
        user__is_active=True, user__is_platform_admin=False,
    ).order_by("pk").values("user__email")[:1]
    companies = Company.objects.filter(status=Company.Status.ACTIVE).annotate(
        admin_email=Subquery(administrator),
    ).order_by("name", "pk")
    query = request.GET.get("q", "").strip()
    if query:
        companies = companies.filter(Q(name__icontains=query) | Q(legal_name__icontains=query))
    return render_platform(request, "companies/workspace_access.html", {
        "workspaces": Paginator(companies, 12).get_page(request.GET.get("page")),
        "query": query,
    })


@platform_admin_required
@require_POST
def platform_workspace_signin(request, pk):
    company = get_object_or_404(Company, pk=pk, status=Company.Status.ACTIVE)
    logout(request)
    request.session[WORKSPACE_SIGNIN_COMPANY] = company.pk
    return redirect("login")


@platform_admin_required
@require_safe
def platform_overview(request):
    companies = Company.objects.order_by("-created_at", "-pk")
    return render_platform(request, "companies/overview.html", {
        "metrics": _company_metrics(companies),
        "recent_companies": companies[:5],
        "pending_status": Company.Status.PENDING,
        "active_status": Company.Status.ACTIVE,
        "suspended_status": Company.Status.SUSPENDED,
    })


@platform_admin_required
@require_safe
def company_list(request):
    companies = Company.objects.order_by("-created_at", "-pk")
    metrics = _company_metrics(companies)
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if query:
        companies = companies.filter(
            Q(name__icontains=query) | Q(legal_name__icontains=query) | Q(email__icontains=query)
        )
    if status in Company.Status.values:
        companies = companies.filter(status=status)
    else:
        status = ""

    page = Paginator(companies, 20).get_page(request.GET.get("page"))
    pagination_query = request.GET.copy()
    pagination_query.pop("page", None)
    return render_platform(request, "companies/list.html", {
        "companies": page,
        "metrics": metrics,
        "query": query,
        "status": status,
        "statuses": Company.Status.choices,
        "pagination_query": pagination_query.urlencode(),
    })


@platform_admin_required
@require_safe
def company_admin_detail(request, pk):
    from documents.models import AuditEvent

    company = get_object_or_404(Company, pk=pk)
    members = company.memberships.select_related("user").order_by("-is_active", "role", "user__username", "pk")
    page = Paginator(members, 20).get_page(request.GET.get("page"))
    lifecycle = AuditEvent.objects.filter(
        company=company,
        event__in=("COMPANY_CREATED", "COMPANY_ACTIVATED", "COMPANY_SUSPENDED", "COMPANY_REACTIVATED"),
    ).select_related("actor").order_by("-created_at", "-pk")[:10]
    return render_platform(request, "companies/detail.html", {
        "company": company,
        "members": page,
        "lifecycle": lifecycle,
    })

@sensitive_post_parameters("admin_password", "admin_password_confirm")
@platform_admin_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def company_create(request):
    form = CompanyCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user, new_admin_account = _get_or_create_invited_user(
            form.cleaned_data["admin_email"].lower(), form.cleaned_data["admin_full_name"], "admin"
        )
        if user.is_platform_admin:
            form.add_error("admin_email", "Choose a company administrator account for this workspace.")
            return render_platform(request, "companies/form.html", {"form": form})
        password = form.cleaned_data.get("admin_password")
        if password and not new_admin_account:
            form.add_error("admin_password", "This account already exists. Leave passwords blank to link it.")
            return render_platform(request, "companies/form.html", {"form": form})
        if password:
            user.set_password(password)
            user.save(update_fields=["password"])
        company = form.save(commit=False)
        company.status = Company.Status.PENDING
        company.save()
        from documents.services import record_audit
        record_audit(company=company, actor=request.user, event="COMPANY_CREATED", obj=company,
                     description=f"Company created in {company.status} state", request=request)
        Membership.objects.get_or_create(user=user, company=company, defaults={"role": Membership.Role.ADMIN})
        if new_admin_account and password:
            messages.success(request, "Company created with administrator password set. Activate the company after verification.")
        elif new_admin_account:
            transaction.on_commit(lambda: _send_user_password_setup(user, request))
            messages.success(request, "Company created in pending state. A password setup email has been queued for the company administrator; activate the company after verification.")
        else:
            messages.success(request, "Company created in pending state and linked to the existing user account. Activate it after verifying the company administrator.")
        return redirect("company_admin_list")
    return render_platform(request, "companies/form.html", {"form": form})

@platform_admin_required
@transaction.atomic
def company_activate(request, pk):
    if request.method != "POST":
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(["POST"])
    company = get_object_or_404(Company.objects.select_for_update(), pk=pk)
    previous_status = company.status
    if previous_status not in (Company.Status.PENDING, Company.Status.SUSPENDED):
        messages.error(request, "This company is already active.")
        return redirect("company_admin_list")
    company.status = Company.Status.ACTIVE
    company.save(update_fields=["status"])
    from documents.services import record_audit
    reactivating = previous_status == Company.Status.SUSPENDED
    record_audit(
        company=company, actor=request.user,
        event="COMPANY_REACTIVATED" if reactivating else "COMPANY_ACTIVATED",
        obj=company,
        description=f"Company status changed from {previous_status} to ACTIVE",
        request=request,
    )
    if reactivating:
        messages.success(request, f"{company.name} is active again.")
        return redirect("company_admin_list")
    # Enable only administrators with an active membership who never completed account
    # setup (unusable password: the provisioning state of a freshly created admin) and
    # send them a time-limited password setup link after the transaction commits. A
    # *disabled account that has a usable password* was disabled deliberately and is
    # never re-enabled here; the platform administrator is told to review it.
    for membership in company.memberships.filter(is_active=True).select_related("user"):
        if membership.role == Membership.Role.ADMIN:
            user = membership.user
            if user.is_platform_admin:
                messages.warning(request, "A platform account is listed as a company administrator. Review the workspace memberships.")
                continue
            needs_password_setup = not user.has_usable_password()
            update_fields = []
            if not user.is_active:
                if needs_password_setup:
                    user.is_active = True
                    update_fields.append("is_active")
                else:
                    messages.warning(request, f"The account for {user.email} is disabled and was NOT re-enabled. Review it before relying on this administrator.")
                    continue
            if needs_password_setup:
                user.set_password(secrets.token_urlsafe(48))
                update_fields.append("password")
            if update_fields:
                user.save(update_fields=update_fields)
            if needs_password_setup:
                transaction.on_commit(lambda user=user: _send_user_password_setup(user, request))
    messages.success(request, f"{company.name} is now active.")
    return redirect("company_admin_list")


@platform_admin_required
@require_POST
@transaction.atomic
def company_suspend(request, pk):
    company = get_object_or_404(Company.objects.select_for_update(), pk=pk)
    if company.status != Company.Status.ACTIVE:
        messages.error(request, "Only active companies can be suspended.")
        return redirect("company_admin_list")
    company.status = Company.Status.SUSPENDED
    company.save(update_fields=["status"])
    from documents.services import record_audit
    record_audit(company=company, actor=request.user, event="COMPANY_SUSPENDED",
                 obj=company, description="Company status changed from ACTIVE to SUSPENDED", request=request)
    messages.success(request, f"{company.name} has been suspended.")
    return redirect("company_admin_list")


from .decorators import company_required, roles_required
from .models import CompanyDocumentSettings
from .forms import CompanyProfileForm, CompanyDocumentSettingsForm


@company_required
@require_safe
def company_logo(request):
    logo = request.active_company.logo
    if logo:
        try:
            response = FileResponse(logo.open("rb"), as_attachment=True, content_type="application/octet-stream")
        except OSError:
            pass
        else:
            response["Cache-Control"] = "private, no-store"
            return response
    raise Http404("Company logo is unavailable.")


@company_required
@require_safe
def company_workspace_logo(request, company_id):
    from documents.branding import image_buffer, prepared_image

    if company_id != request.active_company.pk:
        raise Http404("Company logo is unavailable.")
    image = prepared_image(request.active_company.logo)
    if image is None:
        raise Http404("Company logo is unavailable.")
    response = FileResponse(image_buffer(image), content_type="image/png")
    response["Cache-Control"] = "private, no-store"
    return response


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
@transaction.atomic
def company_settings(request):
    from .branding_storage import DATABASE_PREFIX, promote_branding
    from .models import CompanyBrandingFile

    company = request.active_company
    is_post = request.method == "POST"
    if is_post:
        company = Company.objects.select_for_update(no_key=True).get(pk=company.pk)
    settings_obj, _ = CompanyDocumentSettings.objects.get_or_create(company=company)
    branding_fields = (
        (company, ("logo",)),
        (settings_obj, ("quotation_watermark", "quotation_signature", "quotation_seal")),
    )
    previous_assets = {getattr(obj, name).name for obj, names in branding_fields for name in names}
    data = request.POST if is_post else None
    files = request.FILES if is_post else None
    profile_form = CompanyProfileForm(data, files, instance=company)
    document_form = CompanyDocumentSettingsForm(data, files, instance=settings_obj)
    if is_post and all((profile_form.is_valid(), document_form.is_valid())):
        from .audit_diff import BANK_FIELDS, describe_changes
        # Capture old -> new values before saving (form.initial holds the old ones).
        changes = describe_changes(profile_form, document_form)
        bank_changes = describe_changes(document_form, only=BANK_FIELDS)
        for obj, names in branding_fields:
            for name in names:
                promote_branding(getattr(obj, name))
        profile_form.save()
        document_form.save()
        current_assets = {getattr(obj, name).name for obj, names in branding_fields for name in names}
        replaced = [name for name in previous_assets - current_assets if name and name.startswith(DATABASE_PREFIX)]
        CompanyBrandingFile.objects.filter(company=company, name__in=replaced).delete()
        from documents.services import record_audit
        record_audit(company=company, actor=request.user, event="COMPANY_SETTINGS_UPDATED",
                     obj=company,
                     description="Updated: " + "; ".join(changes) if changes else "Saved with no field values changed",
                     request=request)
        if bank_changes:
            # A separate, filterable event so a bank-detail change is never lost to truncation.
            record_audit(company=company, actor=request.user, event="COMPANY_BANK_DETAILS_CHANGED",
                         obj=company, description="; ".join(bank_changes), request=request)
        messages.success(request, "Company profile and document settings updated.")
        return redirect("company_settings")
    return render(request, "companies/settings.html", {
        "profile_form": profile_form, "document_form": document_form, "settings_invalid": is_post,
    })


@roles_required(Membership.Role.ADMIN)
def team_members(request):
    members = Membership.objects.filter(company=request.active_company).select_related("user").order_by("role", "user__email")
    return render(request, "companies/team.html", {"members": members, "role_choices": Membership.Role.choices})


@roles_required(Membership.Role.ADMIN)
@transaction.atomic
def team_invite(request):
    form = MembershipInviteForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if not _lock_team_access(request):
            return HttpResponseForbidden("Company administrator access is required.")
        email = form.cleaned_data["email"].strip().lower()
        user, created = _get_or_create_invited_user(email, form.cleaned_data["full_name"], "member")
        # One neutral response for every outcome, so a company admin cannot use this form
        # to learn whether an email address has an account elsewhere on the platform, or
        # whether that account is disabled or privileged.
        neutral = (f"Invitation processed for {email}. New users receive a password setup email; "
                   "eligible existing users appear in the team list.")
        if user is not None and (not user.is_active or user.is_platform_admin or user.is_staff or user.is_superuser):
            logger.warning("Refused to add user id %s to company id %s (disabled or privileged account).", user.pk, request.active_company.pk)
            messages.success(request, neutral)
            return redirect("company_team")
        membership, was_created = Membership.objects.get_or_create(
            user=user, company=request.active_company,
            defaults={"role": form.cleaned_data["role"], "is_active": True},
        )
        if not was_created:
            if membership.is_active:
                form.add_error("email", "This user already has an active membership in this company.")
                return render(request, "companies/team_invite.html", {"form": form})
            membership.is_active = True
            membership.role = form.cleaned_data["role"]
            membership.save(update_fields=["is_active", "role"])
        from documents.services import record_audit
        record_audit(company=request.active_company, actor=request.user, event="MEMBER_INVITED",
                     obj=membership, description=f"Membership activated for {email} with role {membership.role}", request=request)
        needs_setup = not user.has_usable_password()
        if needs_setup:
            user.set_password(secrets.token_urlsafe(48))
            user.save(update_fields=["password"])
        if created or needs_setup:
            transaction.on_commit(lambda user=user: _send_user_password_setup(user, request))
        else:
            transaction.on_commit(lambda user=user, membership=membership: _notify_added_to_company(user, membership))
        messages.success(request, neutral)
        return redirect("company_team")
    return render(request, "companies/team_invite.html", {"form": form})


def _lock_team_access(request):
    company = Company.objects.select_for_update().get(pk=request.active_company.pk)
    return company.status == Company.Status.ACTIVE and Membership.objects.filter(
        pk=request.active_membership.pk, company=company, user=request.user,
        user__is_active=True, is_active=True, role=Membership.Role.ADMIN,
    ).exists()


def _is_last_usable_admin(membership):
    return membership.user.is_active and not Membership.objects.filter(
        company_id=membership.company_id, is_active=True,
        user__is_active=True, role=Membership.Role.ADMIN,
    ).exclude(pk=membership.pk).exists()


@roles_required(Membership.Role.ADMIN)
@transaction.atomic
def team_change_role(request, pk):
    if request.method != "POST":
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(["POST"])
    if not _lock_team_access(request):
        return HttpResponseForbidden("Company administrator access is required.")
    membership = get_object_or_404(Membership.objects.select_for_update(), pk=pk, company=request.active_company, is_active=True)
    form = MembershipRoleForm(request.POST)
    if form.is_valid():
        new_role = form.cleaned_data["role"]
        if (membership.role == Membership.Role.ADMIN and new_role != Membership.Role.ADMIN
                and _is_last_usable_admin(membership)):
            messages.error(request, "The company must retain at least one active administrator.")
            return redirect("company_team")
        old_role = membership.role
        membership.role = new_role
        membership.save(update_fields=["role"])
        from documents.services import record_audit
        record_audit(company=request.active_company, actor=request.user, event="MEMBER_ROLE_CHANGED", obj=membership,
                     description=f"{membership.user.email}: {old_role} → {new_role}", request=request)
        messages.success(request, "Membership role updated.")
    return redirect("company_team")


@roles_required(Membership.Role.ADMIN)
@transaction.atomic
def team_revoke(request, pk):
    if request.method != "POST":
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(["POST"])
    if not _lock_team_access(request):
        return HttpResponseForbidden("Company administrator access is required.")
    membership = get_object_or_404(Membership.objects.select_for_update(), pk=pk, company=request.active_company, is_active=True)
    if membership.role == Membership.Role.ADMIN and _is_last_usable_admin(membership):
        messages.error(request, "The company must retain at least one active administrator.")
        return redirect("company_team")
    membership.is_active = False
    membership.save(update_fields=["is_active"])
    if request.session.get("active_membership_id") == membership.pk:
        request.session.pop("active_membership_id", None)
    from documents.services import record_audit
    record_audit(company=request.active_company, actor=request.user, event="MEMBER_ACCESS_REVOKED", obj=membership,
                 description=f"Company access revoked for {membership.user.email}", request=request)
    messages.success(request, f"Access revoked for {membership.user.email}.")
    return redirect("company_team")


@roles_required(Membership.Role.ADMIN, Membership.Role.MANAGER)
def company_audit_log(request):
    from documents.models import AuditEvent
    events = AuditEvent.objects.filter(company=request.active_company).select_related("actor")
    page = Paginator(events, 50).get_page(request.GET.get("page"))
    return render(request, "companies/audit_log.html", {"events": page})


@sensitive_post_parameters("new_password1", "new_password2")
@platform_admin_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def company_admin_password(request, pk, member_pk):
    company = get_object_or_404(Company, pk=pk)
    member = get_object_or_404(Membership.objects.select_for_update(), pk=member_pk, company=company, role=Membership.Role.ADMIN, is_active=True)
    user = get_object_or_404(User.objects.select_for_update(), pk=member.user_id, is_active=True, is_platform_admin=False, is_superuser=False, is_staff=False)
    form = CompanyAdminPasswordForm(user, request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        form.save()
        from documents.services import record_audit
        record_audit(company=company, actor=request.user, event="COMPANY_ADMIN_PASSWORD_RESET", obj=user, description="Platform administrator reset company administrator password", request=request)
        messages.success(request, "Administrator password updated. Existing sessions will require reauthentication.")
        return redirect("company_admin_detail", pk=company.pk)
    return render_platform(request, "companies/admin_password.html", {"company": company, "member": member, "form": form})


@sensitive_post_parameters('password')
@platform_admin_required
@require_http_methods(['GET', 'POST'])
def company_permanent_delete(request, pk):
    from django.core.exceptions import ValidationError
    from django.db.models.deletion import ProtectedError
    from .deletion import counts, purge
    company = get_object_or_404(Company, pk=pk)
    if request.method == 'POST':
        try:
            with transaction.atomic():
                company = get_object_or_404(Company.objects.select_for_update(), pk=pk)
                if company.status == Company.Status.ACTIVE:
                    raise ValidationError('Suspend the company before deleting it.')
                if request.POST.get('company_name') != company.name:
                    raise ValidationError('Enter the exact company name.')
                if not request.user.check_password(request.POST.get('password', '')):
                    raise ValidationError('Your administrator password is incorrect.')
                if request.POST.get('confirm') != 'yes':
                    raise ValidationError('Confirm permanent deletion.')
                name, company_id = company.name, company.pk
                purge(company)
                transaction.on_commit(lambda: logger.warning('Company permanently deleted: company_id=%s actor_id=%s', company_id, request.user.pk))
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        except (ProtectedError, IntegrityError):
            messages.error(request, 'Deletion blocked by related records. No changes were committed.')
        else:
            messages.success(request, f'{name} was permanently deleted.')
            return redirect('company_admin_list')
        company = get_object_or_404(Company, pk=pk)
    return render_platform(request, 'companies/permanent_delete.html', {'company': company, 'record_counts': counts(company)})
