from django.contrib import admin
from .models import PurchaseOrder, PurchaseOrderItem


class PurchaseOrderItemInline(admin.TabularInline):
    model = PurchaseOrderItem
    extra = 0
    readonly_fields = ("taxable_amount", "cgst_amount", "sgst_amount", "igst_amount", "line_total")


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    list_display = ("document_number", "company", "vendor", "document_date", "status", "grand_total")
    list_filter = ("company", "status", "document_date")
    search_fields = ("document_number", "vendor__name")
    readonly_fields = ("document_number", "subtotal", "discount_total", "taxable_total", "cgst_total", "sgst_total", "igst_total", "tax_total", "grand_total", "finalized_at")
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    inlines = [PurchaseOrderItemInline]
