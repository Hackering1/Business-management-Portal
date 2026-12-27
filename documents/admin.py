from django.contrib import admin
from core.admin import ReadOnlyBusinessAdmin
from .models import AuditEvent, DocumentAttachment, DocumentHistory, DocumentSequence, DocumentEmailLog


@admin.register(DocumentSequence)
class DocumentSequenceAdmin(ReadOnlyBusinessAdmin):
    list_display = ("company", "document_type", "financial_year", "prefix", "last_number")
    list_filter = ("document_type", "financial_year")
    search_fields = ("company__name",)


@admin.register(DocumentHistory)
class DocumentHistoryAdmin(admin.ModelAdmin):
    list_display = ("company", "action", "description", "actor", "created_at")
    list_filter = ("company", "action")
    readonly_fields = ("company", "content_type", "object_id", "action", "description", "actor", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DocumentAttachment)
class DocumentAttachmentAdmin(admin.ModelAdmin):
    list_display = ("company", "document_type", "original_filename", "generated_by", "created_at")
    list_filter = ("company", "document_type")
    readonly_fields = ("company", "content_type", "object_id", "document_type", "file_reference", "original_filename", "generated_by", "created_at")
    fields = readonly_fields

    @admin.display(description="Private file reference")
    def file_reference(self, obj):
        return obj.file.name

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DocumentEmailLog)
class DocumentEmailLogAdmin(admin.ModelAdmin):
    list_display = ("document_type", "recipient", "status", "sent_by", "created_at")
    list_filter = ("company", "document_type", "status")
    search_fields = ("recipient", "subject")
    readonly_fields = tuple(field.name for field in DocumentEmailLog._meta.fields)
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("company", "event", "description", "actor", "created_at")
    list_filter = ("company", "event", "created_at")
    search_fields = ("description", "object_type", "object_id", "actor__email")
    readonly_fields = tuple(field.name for field in AuditEvent._meta.fields)

    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False
