from functools import wraps

from django.shortcuts import render
from companies.decorators import company_required
from companies.models import Membership
from .models import InventorySettings

ADMIN = Membership.Role.ADMIN
MANAGERS = (ADMIN, Membership.Role.MANAGER)


def enabled(company):
    return InventorySettings.objects.filter(company=company, is_enabled=True).exists()


def inventory_required(*roles, activation=True):
    def decorator(view):
        @company_required
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if (roles and request.active_membership.role not in roles) or (activation and not enabled(request.active_company)):
                return render(request, '403.html', status=403)
            return view(request, *args, **kwargs)
        return wrapped
    return decorator
