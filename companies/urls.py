from django.urls import path
from . import views
urlpatterns = [
    path("select/", views.select_company, name="company_select"),
    path("logo/", views.company_logo, name="company_logo"),
    path("<int:company_id>/workspace-logo/", views.company_workspace_logo, name="company_workspace_logo"),
    path("settings/", views.company_settings, name="company_settings"),
    path("team/", views.team_members, name="company_team"),
    path("team/invite/", views.team_invite, name="company_team_invite"),
    path("team/<int:pk>/role/", views.team_change_role, name="company_team_change_role"),
    path("team/<int:pk>/revoke/", views.team_revoke, name="company_team_revoke"),
    path("audit/", views.company_audit_log, name="company_audit_log"),
    path("admin/", views.company_list, name="company_admin_list"),
    path("admin/workspace-access/", views.platform_workspace_access, name="platform_workspace_access"),
    path("admin/workspace-access/<int:pk>/signin/", views.platform_workspace_signin, name="platform_workspace_signin"),
    path("admin/overview/", views.platform_overview, name="platform_overview"),
    path("admin/create/", views.company_create, name="company_create"),
    path("admin/<int:pk>/", views.company_admin_detail, name="company_admin_detail"),
    path("admin/<int:pk>/members/<int:member_pk>/password/", views.company_admin_password, name="company_admin_password"),
    path("admin/<int:pk>/delete/", views.company_permanent_delete, name="company_permanent_delete"),
    path("admin/<int:pk>/activate/", views.company_activate, name="company_activate"),
    path("admin/<int:pk>/suspend/", views.company_suspend, name="company_suspend"),
]
