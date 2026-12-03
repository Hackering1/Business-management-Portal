from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("core.urls")),
    path("accounts/", include("accounts.urls")),
    path("companies/", include("companies.urls")),
    path("clients/", include("clients.urls")),
    path("vendors/", include("vendors.urls")),
    path("enquiries/", include("enquiries.urls")),
    path("documents/", include("documents.urls")),
    path("quotations/", include("quotations.urls")),
    path("purchase-orders/", include("purchase_orders.urls")),
    path("invoices/", include("invoices.urls")),
    path("payments/", include("payments.urls")),
    path("reports/", include("reports.urls")),
    path("inventory/", include("inventory.urls")),
]
