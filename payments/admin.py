from django.contrib import admin
from .models import InvoicePayment

@admin.register(InvoicePayment)
class InvoicePaymentAdmin(admin.ModelAdmin):
    list_display = ("invoice", "company", "payment_date", "amount", "method", "received_by")
    list_filter = ("company", "method", "payment_date")
    search_fields = ("invoice__document_number", "reference", "invoice__client__name")
    readonly_fields = ("company", "invoice", "payment_date", "amount", "method", "reference", "notes", "received_by", "created_at", "updated_at")
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False
