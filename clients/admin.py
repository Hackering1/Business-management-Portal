from django.contrib import admin
from core.admin import ReadOnlyBusinessAdmin
from .models import Client
@admin.register(Client)
class ClientAdmin(ReadOnlyBusinessAdmin):
    list_display = ("name", "company", "email", "phone", "is_active", "created_at")
    list_filter = ("company", "is_active")
    search_fields = ("name", "email", "gstin")
