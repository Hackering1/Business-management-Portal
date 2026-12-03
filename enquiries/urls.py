from django.shortcuts import redirect
from django.urls import path
from django.views.decorators.http import require_safe

from companies.decorators import company_required

from . import views


@company_required
@require_safe
def retired_enquiry_screen(request, pk=None):
    return redirect("quotation_list")


urlpatterns = [
    path("", retired_enquiry_screen, name="enquiry_list"),
    path("new/", retired_enquiry_screen, name="enquiry_create"),
    path("<int:pk>/", retired_enquiry_screen, name="enquiry_detail"),
    path("<int:pk>/edit/", retired_enquiry_screen, name="enquiry_edit"),
    path("<int:pk>/delete/", retired_enquiry_screen, name="enquiry_delete"),
    path("<int:pk>/pdf/", views.enquiry_download_pdf, name="enquiry_download_pdf"),
]
