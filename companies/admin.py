from django.contrib import admin
from core.admin import ReadOnlyBusinessAdmin
from .models import Company, Membership, CompanyDocumentSettings


@admin.register(Company)
class CompanyAdmin(ReadOnlyBusinessAdmin):
    list_display = ("name", "status", "gstin", "state_code", "email", "created_at")
    list_filter = ("status", "state_code")
    search_fields = ("name", "legal_name", "email", "gstin")


@admin.register(Membership)
class MembershipAdmin(ReadOnlyBusinessAdmin):
    list_display = ("user", "company", "role", "is_active")
    list_filter = ("role", "is_active", "company")


@admin.register(CompanyDocumentSettings)
class CompanyDocumentSettingsAdmin(ReadOnlyBusinessAdmin):
    list_display = ("company", "quotation_prefix", "purchase_order_prefix", "invoice_prefix", "updated_at")
    search_fields = ("company__name",)
