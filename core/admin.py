from django.contrib import admin


class ReadOnlyBusinessAdmin(admin.ModelAdmin):
    """Expose records to platform operators while keeping writes in portal workflows."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
