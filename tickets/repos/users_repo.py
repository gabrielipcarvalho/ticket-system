"""User repository — user queries for admin portal and assignee dropdowns."""

import logging
import math
from uuid import UUID

logger = logging.getLogger(__name__)

from django.db.models import Q

from accounts.constants.roles import ASSIGNABLE_ROLES, Role
from accounts.models import User
from tickets.repos.errors import NotFoundError
from tickets.repos.mappers import user_to_dto
from tickets.types.repo_dto import StaffUserSummary, UserDetail


def list_staff_users() -> list[StaffUserSummary]:
    """Return active users with assignable roles (staff + admin).

    Superusers are excluded everywhere in the portal — they are
    Django-admin-only accounts, never assignable or listable.
    """
    users = User.objects.filter(
        role__in=[r.value for r in ASSIGNABLE_ROLES],
        is_active=True,
        is_superuser=False,
    ).order_by("first_name", "last_name")
    return [
        StaffUserSummary(
            id=u.id,
            full_name=u.get_full_name() or u.email,
            email=u.email,
        )
        for u in users
    ]


def count_pending_users() -> int:
    """Count users awaiting approval (is_active=False). Superusers hidden."""
    return User.objects.filter(is_active=False, is_superuser=False).count()


def list_pending_users() -> list[UserDetail]:
    """Return all inactive users, newest first. Superusers hidden."""
    users = (
        User.objects.filter(is_active=False, is_superuser=False)
        .select_related("organization")
        .order_by("-created_at")
    )
    return [user_to_dto(u) for u in users]


def get_user(user_id: UUID) -> UserDetail:
    """Fetch a single user by PK. Raises NotFoundError if missing."""
    try:
        u = User.objects.select_related("organization").get(pk=user_id)
    except User.DoesNotExist:
        raise NotFoundError("User", str(user_id))
    return user_to_dto(u)


def approve_user(user_id: UUID) -> None:
    """Activate an inactive user. Raises NotFoundError if not found or already active."""
    updated = User.objects.filter(
        pk=user_id, is_active=False, is_superuser=False
    ).update(is_active=True)
    if updated == 0:
        raise NotFoundError("User", str(user_id))


def reject_user(user_id: UUID) -> None:
    """Delete an inactive user. Raises ValueError if user has tickets (PROTECT constraint)."""
    from tickets.models import Ticket

    try:
        user = User.objects.get(pk=user_id, is_active=False, is_superuser=False)
    except User.DoesNotExist:
        raise NotFoundError("User", str(user_id))
    if Ticket.objects.filter(requester=user).exists():
        raise ValueError("Cannot reject — user has existing tickets.")
    user.delete()


def list_all_users(
    *,
    page: int = 1,
    page_size: int = 25,
    search: str | None = None,
    organization_id=None,
    role: str | None = None,
    is_active: bool | None = None,
    ordering: str = "-created_at",
):
    """Return paginated, filtered user list for staff admin. Superusers hidden."""
    qs = User.objects.select_related("organization").filter(is_superuser=False)
    if search:
        qs = qs.filter(
            Q(first_name__icontains=search)
            | Q(last_name__icontains=search)
            | Q(email__icontains=search)
        )
    if organization_id is not None:
        qs = qs.filter(organization_id=organization_id)
    if role is not None:
        qs = qs.filter(role=role)
    if is_active is not None:
        qs = qs.filter(is_active=is_active)

    allowed = {
        "created_at", "-created_at", "email", "-email",
        "first_name", "-first_name", "last_name", "-last_name",
        "role", "-role", "is_active", "-is_active",
    }
    if ordering not in allowed:
        ordering = "-created_at"

    total = qs.count()
    total_pages = max(1, math.ceil(total / page_size))
    page = max(1, min(page, total_pages))
    offset = (page - 1) * page_size
    users = [user_to_dto(u) for u in qs.order_by(ordering)[offset : offset + page_size]]
    return users, total, page, total_pages


def list_org_users(organization_id) -> list[UserDetail]:
    """Return all users in an organization, sorted by name. Superusers hidden."""
    users = (
        User.objects.filter(organization_id=organization_id, is_superuser=False)
        .select_related("organization")
        .order_by("last_name", "first_name")
    )
    return [user_to_dto(u) for u in users]


def update_user_fields(user_id, **fields) -> UserDetail:
    """Update specific fields on a user. Returns updated UserDetail."""
    try:
        user = User.objects.select_related("organization").get(pk=user_id)
    except User.DoesNotExist:
        raise NotFoundError("User", str(user_id))
    for key, value in fields.items():
        setattr(user, key, value)
    user.save(update_fields=list(fields.keys()) + ["updated_at"])
    return user_to_dto(user)


def toggle_org_admin(user_id, organization_id, is_org_admin: bool) -> None:
    """Toggle org admin status for a user within their organization."""
    updated = User.objects.filter(
        pk=user_id, organization_id=organization_id, is_superuser=False
    ).update(is_org_admin=is_org_admin)
    if updated == 0:
        raise NotFoundError("User", str(user_id))


def toggle_user_active(user_id, organization_id, is_active: bool) -> None:
    """Toggle active status for a user within their organization."""
    updated = User.objects.filter(
        pk=user_id, organization_id=organization_id, is_superuser=False
    ).update(is_active=is_active)
    if updated == 0:
        raise NotFoundError("User", str(user_id))


def set_global_unsubscribe(user_id: UUID, *, unsubscribed: bool) -> None:
    """Set User.global_unsubscribe flag. Raises NotFoundError if user doesn't exist."""
    updated = User.objects.filter(pk=user_id).update(global_unsubscribe=unsubscribed)
    if updated == 0:
        raise NotFoundError("User", str(user_id))
    logger.info("User %s global_unsubscribe set to %s", user_id, unsubscribed)


def list_org_admins(organization_id: UUID) -> list[UserDetail]:
    """Return active org admins for a given organization. Superusers hidden."""
    users = (
        User.objects.filter(
            organization_id=organization_id,
            is_org_admin=True,
            is_active=True,
            is_superuser=False,
        )
        .select_related("organization")
        .order_by("last_name", "first_name")
    )
    return [user_to_dto(u) for u in users]


def get_global_unsubscribe_set(user_ids: list[UUID]) -> set[UUID]:
    """Return the subset of user_ids where global_unsubscribe=True. Single DB query."""
    if not user_ids:
        return set()
    return set(
        User.objects.filter(
            pk__in=user_ids,
            global_unsubscribe=True,
        ).values_list("pk", flat=True)
    )


def list_users_by_ids(user_ids: list[UUID]) -> list[UserDetail]:
    """Batch-fetch active users by ID for notification fan-out.

    Returns active users only. The caller is responsible for filtering
    globally-unsubscribed users via get_global_unsubscribe_set() if needed.
    Order is not guaranteed.
    """
    if not user_ids:
        return []
    users = (
        User.objects
        .filter(pk__in=user_ids, is_active=True)
        .select_related("organization")
    )
    return [user_to_dto(u) for u in users]


def search_mentionable_users(
    query: str,
    ticket_id: UUID,
    requester_org_id: UUID | None,
    limit: int = 10,
) -> list[UserDetail]:
    """
    Search for active users mentionable in a ticket context.

    Priority: ticket participants > same org > staff.
    Returns up to `limit` results matching name or email.
    """
    from tickets.models import TicketParticipant

    query = query.strip()
    if not query:
        return []

    name_or_email = (
        Q(first_name__icontains=query)
        | Q(last_name__icontains=query)
        | Q(email__icontains=query)
    )

    base_qs = User.objects.filter(
        name_or_email, is_active=True, is_superuser=False
    ).select_related("organization")

    # Gather participant user IDs for prioritization
    participant_user_ids = set(
        TicketParticipant.objects.filter(
            ticket_id=ticket_id,
            user_id__isnull=False,
        ).values_list("user_id", flat=True)
    )

    results: list[UserDetail] = []
    seen_ids: set[UUID] = set()

    def _add_users(qs, cap):
        for u in qs:
            if u.id in seen_ids:
                continue
            seen_ids.add(u.id)
            results.append(user_to_dto(u))
            if len(results) >= cap:
                return

    # Tier 1: participants matching query
    if participant_user_ids:
        _add_users(
            base_qs.filter(pk__in=participant_user_ids).order_by("first_name", "last_name"),
            limit,
        )
    if len(results) >= limit:
        return results[:limit]

    # Tier 2: same org members
    if requester_org_id is not None:
        _add_users(
            base_qs.filter(organization_id=requester_org_id).order_by("first_name", "last_name"),
            limit,
        )
    if len(results) >= limit:
        return results[:limit]

    # Tier 3: staff users
    _add_users(
        base_qs.filter(role__in=["staff", "admin"]).order_by("first_name", "last_name"),
        limit,
    )

    return results[:limit]


def get_user_by_email(email: str) -> UserDetail | None:
    """Fetch a user by email. Returns None if not found."""
    try:
        u = User.objects.select_related("organization").get(email__iexact=email)
    except User.DoesNotExist:
        return None
    return user_to_dto(u)


def upsert_portal_admin(
    *,
    email: str,
    organization_id: UUID,
    password: str | None,
    first_name: str,
    last_name: str,
) -> tuple[UserDetail, bool]:
    """Create or promote a portal admin (role=admin, active) in `organization_id`.

    Returns (user, changed). Superusers are refused: they are Django-admin-only.
    An existing user's password is only changed when `password` is given.
    """
    user = User.objects.filter(email__iexact=email).first()
    if user is None:
        user = User.objects.create_user(
            email,
            password,
            first_name=first_name,
            last_name=last_name,
            organization_id=organization_id,
            role=Role.ADMIN,
            is_active=True,
        )
        return user_to_dto(user), True
    if user.is_superuser:
        raise ValueError(f"{email} is a superuser; superusers cannot use the portal.")
    changed = False
    for field, value in (("role", Role.ADMIN), ("organization_id", organization_id), ("is_active", True)):
        if getattr(user, field) != value:
            setattr(user, field, value)
            changed = True
    if password:
        user.set_password(password)
        changed = True
    if changed:
        user.save()
    return user_to_dto(user), changed
