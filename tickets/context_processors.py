from django.conf import settings

from accounts.constants.roles import STAFF_ROLES
from config.branding import get_brand_context
from tickets.repos import users_repo


def branding(request):
    """Expose the configured brand values to every template as `brand`."""
    return {"brand": get_brand_context()}


def new_ticket_url(request):
    """Provide the correct 'New Ticket' URL, staff role flag, pending user count,
    and suggestion board access flag.
    """
    result = {
        "new_ticket_url": "/tickets/new/",
        "is_staff_role": False,
        "pending_user_count": 0,
        "can_access_suggestions": False,
    }
    if not hasattr(request, "user") or not request.user.is_authenticated:
        return result
    user = request.user
    result["is_staff_role"] = user.role in STAFF_ROLES
    result["can_access_suggestions"] = (
        result["is_staff_role"]
        or (user.is_org_admin and user.organization_id is not None)
    )
    if result["is_staff_role"]:
        result["pending_user_count"] = users_repo.count_pending_users()
    if (
        user.organization_id is not None
        and user.organization is not None
        and user.organization.slug in settings.SERVICE_LINE_ORG_SLUGS
    ):
        result["new_ticket_url"] = "/tickets/new/service-line/"
    return result
