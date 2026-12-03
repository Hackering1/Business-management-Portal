from django.urls import path
from . import views
from .health import readiness
urlpatterns = [
    path("", views.home, name="home"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("health/ready/", readiness, name="readiness"),
    path("search/", views.workspace_search, name="workspace_search"),
]
