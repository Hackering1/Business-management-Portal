from django.contrib import admin
from .models import Quotation, QuotationItem


class QuotationItemInline(admin.TabularInline):
    model = QuotationItem
    extra = 0
    readonly_fields = ("taxable_amount", "cgst_amount", "sgst_amount", "igst_amount", "line_total")


@admin.register(Quotation)
class QuotationAdmin(admin.ModelAdmin):
    list_display = ("document_number", "company", "client", "document_date", "status", "grand_total")
    list_filter = ("company", "status", "document_date")
    search_fields = ("document_number", "client__name", "subject")
    readonly_fields = ("document_number", "subtotal", "discount_total", "taxable_total", "cgst_total", "sgst_total", "igst_total", "tax_total", "grand_total", "finalized_at")
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    inlines = [QuotationItemInline]
