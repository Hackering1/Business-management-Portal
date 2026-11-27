from django.contrib import admin
from core.admin import ReadOnlyBusinessAdmin
from .models import Enquiry
@admin.register(Enquiry)
class EnquiryAdmin(ReadOnlyBusinessAdmin):
 list_display=("enquiry_number","title","company","client","status","priority","assigned_to"); list_filter=("company","status","priority"); search_fields=("enquiry_number","title","client__name"); readonly_fields=("enquiry_number","created_by","created_at","updated_at")
