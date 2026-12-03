from .permissions import MANAGERS


def can_manage(request):
    return request.active_membership.role in MANAGERS


def catalogue(request, model):
    qs = model.objects.filter(company=request.active_company)
    if not can_manage(request):
        qs = qs.filter(is_active=True)
    return qs
