from django.contrib.admin import AdminSite
from django.contrib.admin.apps import AdminConfig


class PlatformAdminSite(AdminSite):
    index_title = "System controls"
    site_title = "TechNext"

    def get_app_list(self, request, app_label=None):
        apps = super().get_app_list(request, app_label)
        app_names = {"purchase_orders": "Purchase orders"}
        model_names = {
            "Company": "Companies",
            "CompanyDocumentSettings": "Company document settings",
            "DocumentHistory": "Document history",
            "Enquiry": "Enquiries",
        }
        for app in apps:
            app["name"] = app_names.get(app["app_label"], app["name"])
            for model in app["models"]:
                model["name"] = model_names.get(model["object_name"], model["name"])
        return apps

    def each_context(self, request):
        context = super().each_context(request)
        definitions = [
            ("Management", {"User": "people", "Group": "shield-check", "Company": "building", "Membership": "person-badge", "CompanyDocumentSettings": "gear"}),
            ("Business records", {"Client": "person-vcard", "Vendor": "truck", "Enquiry": "inbox", "Quotation": "file-earmark-text", "PurchaseOrder": "cart", "Invoice": "receipt", "Payment": "wallet2"}),
            ("Monitoring", {"AuditEvent": "activity", "DocumentEmailLog": "envelope", "DocumentAttachment": "paperclip", "DocumentHistory": "clock-history", "DocumentSequence": "hash"}),
        ]
        models = [m for a in context["available_apps"] for m in a["models"] if m.get("admin_url")]
        groups = []
        used = set()
        for label, icons in definitions:
            links = [dict(m, icon=icons[m["object_name"]]) for m in models if m["object_name"] in icons]
            used.update(m["admin_url"] for m in links)
            if links:
                groups.append({"label": label, "links": links})
        remaining = [dict(m, icon="folder2") for m in models if m["admin_url"] not in used]
        if remaining:
            groups.append({"label": "Other records", "links": remaining})
        context["system_nav_groups"] = groups
        return context

    def index(self, request, extra_context=None):
        from django.contrib.auth import get_user_model
        from django.urls import reverse
        from companies.models import Company
        from invoices.models import Invoice
        from documents.models import DocumentEmailLog, AuditEvent

        if not self.has_permission(request):
            return super().index(request, extra_context)
        metrics = [
            {"label": "Company workspaces", "value": Company.objects.count(), "icon": "buildings", "url": reverse("company_admin_list")},
            {"label": "Active users", "value": get_user_model().objects.filter(is_active=True).count(), "icon": "people", "url": reverse("admin:accounts_user_changelist")},
            {"label": "Invoices", "value": Invoice.objects.count(), "icon": "receipt", "url": reverse("admin:invoices_invoice_changelist")},
            {"label": "Emails submitted", "value": DocumentEmailLog.objects.filter(status=DocumentEmailLog.Status.SENT).count(), "icon": "envelope-check", "url": reverse("admin:documents_documentemaillog_changelist")},
        ]
        activity = list(AuditEvent.objects.select_related("company", "actor").order_by("-created_at", "-pk")[:6])
        for event in activity:
            event.ui_label = str(event.event).replace("_", " ").capitalize()
        context = {
            "system_metrics": metrics,
            "system_companies": Company.objects.order_by("-created_at", "-pk")[:5],
            "system_activity": activity,
            **(extra_context or {}),
        }
        return super().index(request, context)

    @property
    def login_form(self):
        from accounts.forms import ThrottledAdminAuthenticationForm
        return ThrottledAdminAuthenticationForm

    def has_permission(self, request):
        return super().has_permission(request) and request.user.is_superuser and request.user.is_platform_admin


class PlatformAdminConfig(AdminConfig):
    default_site = "config.admin_site.PlatformAdminSite"
