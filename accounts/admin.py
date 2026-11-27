from django import forms
from django.apps import apps
from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group, Permission
from .models import User
@admin.register(User)
class PortalUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Portal profile", {"fields": ("full_name", "is_platform_admin")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Portal profile", {"fields": ("email", "full_name", "is_platform_admin")}),)


    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj is not None and obj.memberships.filter(role="ADMIN", is_active=True).exists():
            return (*fields, "is_active")
        return fields

    def has_delete_permission(self, request, obj=None):
        return False


class GroupPermissionWidget(forms.CheckboxSelectMultiple):
    template_name = "accounts/group_permissions.html"

    def optgroups(self, name, value, attrs=None):
        sections = {}
        for _, options, _ in super().optgroups(name, value, attrs):
            for option in options:
                permission = option["value"].instance
                app_label = permission.content_type.app_label
                try:
                    label = apps.get_app_config(app_label).verbose_name
                except LookupError:
                    label = app_label.replace("_", " ").title()
                section = sections.setdefault(app_label, (label, [], len(sections)))
                section[1].append(option)
        return sorted(sections.values(), key=lambda section: section[0].casefold())

    class Media:
        js = ("js/group-permissions.js",)


class GroupPermissionForm(forms.ModelForm):
    permissions = forms.ModelMultipleChoiceField(
        label="Permissions",
        required=False,
        queryset=Permission.objects.select_related("content_type").order_by(
            "content_type__app_label", "content_type__model", "name", "pk",
        ),
        widget=GroupPermissionWidget,
        help_text="Choose system permissions by module. Company roles are managed in the company workspace.",
    )

    class Meta:
        model = Group
        fields = ("name", "permissions")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["permissions"].label_from_instance = lambda permission: permission.name


admin.site.unregister(Group)


@admin.register(Group)
class PortalGroupAdmin(GroupAdmin):
    form = GroupPermissionForm
    filter_horizontal = ()
