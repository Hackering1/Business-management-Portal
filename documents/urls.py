from django.urls import path
from . import views

urlpatterns = [
    path("", views.document_center, name="document_center"),
    path("<str:app_name>/<int:pk>/preview/", views.document_preview, name="document_preview"),
    path("<str:app_name>/<int:pk>/pdf/", views.document_inline_pdf, name="document_inline_pdf"),
    path("<str:app_name>/<int:pk>/download/", views.document_download, name="document_download"),
    path("<str:app_name>/<int:pk>/finalize/", views.document_finalize, name="document_finalize"),
    path("<str:app_name>/<int:pk>/duplicate/", views.document_duplicate, name="document_duplicate"),
    path("<str:app_name>/<int:pk>/email/", views.document_email, name="document_email"),
]
