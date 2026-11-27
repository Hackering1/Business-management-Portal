from django.urls import path
from . import views

urlpatterns = [
    path("", views.purchase_order_list, name="purchase_order_list"),
    path("new/", views.purchase_order_create, name="purchase_order_create"),
    path("<int:pk>/", views.purchase_order_detail, name="purchase_order_detail"),
    path("<int:pk>/edit/", views.purchase_order_edit, name="purchase_order_edit"),
    path("<int:pk>/delete/", views.purchase_order_delete, name="purchase_order_delete"),
    path("<int:pk>/status/<str:status>/", views.purchase_order_set_status, name="purchase_order_set_status"),
]
