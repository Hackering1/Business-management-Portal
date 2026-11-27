from django.urls import path
from . import views

urlpatterns = [
    path("", views.report_dashboard, name="report_dashboard"),
    path("invoices.csv", views.invoice_report_csv, name="invoice_report_csv"),
]
