from django.urls import path
from . import views

urlpatterns = [
    path("", views.quotation_list, name="quotation_list"),
    path("new/", views.quotation_create, name="quotation_create"),
    path("<int:pk>/", views.quotation_detail, name="quotation_detail"),
    path("<int:pk>/edit/", views.quotation_edit, name="quotation_edit"),
    path("<int:pk>/delete/", views.quotation_delete, name="quotation_delete"),
    path("<int:pk>/status/<str:status>/", views.quotation_set_status, name="quotation_set_status"),
    path("<int:pk>/convert-to-invoice/", views.quotation_convert_to_invoice, name="quotation_convert_to_invoice"),
]
