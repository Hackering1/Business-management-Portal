from django.utils.deprecation import MiddlewareMixin
from .models import Membership

class ActiveCompanyMiddleware(MiddlewareMixin):
    """Resolve a user's active company from session; never trusts a client-supplied company ID."""
    def process_request(self, request):
        request.active_company = None
        request.active_membership = None
        if not request.user.is_authenticated:
            return
        if request.user.is_platform_admin:
            request.session.pop("active_membership_id", None)
            return
        membership_id = request.session.get("active_membership_id")
        if membership_id:
            membership = Membership.objects.select_related("company").filter(
                id=membership_id, user=request.user, is_active=True,
                company__status="ACTIVE", role__in=Membership.Role.values
            ).first()
            if membership:
                request.active_membership = membership
                request.active_company = membership.company
            else:
                # Do not retain stale, revoked, foreign-user, or suspended-company
                # selections in the session. The next request must select a valid
                # workspace again.
                request.session.pop("active_membership_id", None)
