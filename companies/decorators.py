from functools import wraps
from django.contrib import messages
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from .models import Membership

def company_required(view_func):
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("login")
        if request.user.is_platform_admin:
            return redirect("company_admin_list")
        membership = getattr(request, "active_membership", None)
        if not getattr(request, "active_company", None) or not membership:
            messages.warning(request, "Select an active company workspace to continue.")
            return redirect("company_select")
        if membership.role not in Membership.Role.values:
            return HttpResponseForbidden("Your company role does not allow workspace access.")
        return view_func(request, *args, **kwargs)
    return wrapped

def roles_required(*roles):
    def decorator(view_func):
        @wraps(view_func)
        @company_required
        def wrapped(request, *args, **kwargs):
            membership = request.active_membership
            if not membership or membership.role not in roles:
                return render(request, "403.html", status=403)
            return view_func(request, *args, **kwargs)
        return wrapped
    return decorator
