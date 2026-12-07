"""
Ticket repository — CRUD operations for the Ticket model.

All ORM access is encapsulated here. Callers receive only Pydantic DTOs.
Reference numbers are randomly generated 8–9 digit integers.
Concurrency safety is ensured by the unique DB constraint + retry on IntegrityError.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime
from uuid import UUID

from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Case, IntegerField, Max, Q, Value, When
from django.db.models.functions import Coalesce, Greatest

from tickets.models import Comment, EventLog, Ticket, TicketAssignee, TicketParticipant
from tickets.repos import assignees_repo
from tickets.repos.errors import ConflictError, NotFoundError, StaleUpdateError, WriteFailedError
from tickets.repos.mappers import ticket_to_dto
from tickets.types.dto import EventEntry, TicketDraft
from tickets.types.repo_dto import TicketDetail

logger = logging.getLogger(__name__)


def _generate_random_reference() -> int:
    """Generate a random 8-or-9-digit reference number, checking for collisions.

    Range: 10 000 000 – 999 999 999  (990 000 000 possible values).
    The exists() check is an optimistic filter; the unique DB constraint
    on Ticket.reference_number is the true concurrency guard.
    """
    for _ in range(10):
        num = secrets.randbelow(990_000_000) + 10_000_000
        if not Ticket.objects.filter(reference_number=num).exists():
            return num
    raise WriteFailedError("Could not generate unique reference number after 10 attempts.")


def create_ticket(
    draft: TicketDraft,
    *,
    actor_id: UUID | None = None,
) -> TicketDetail:
    """
    Persist a new ticket from a validated TicketDraft.

    Atomically creates the Ticket row and an initial 'created' EventLog entry.
    Returns a TicketDetail DTO.
    """
    max_attempts = 3
    for attempt in range(max_attempts):
        try:
            with transaction.atomic():
                ref_num = _generate_random_reference()

                ticket = Ticket(
                    reference_number=ref_num,
                    title=draft.title,
                    description=draft.description,
                    pathway=draft.pathway,
                    service_line=draft.service_line,
                    status=draft.status,
                    urgency=draft.urgency,
                    requester_id=draft.requester_id,
                    organization_id=draft.organization_id,
                    opened_on_behalf=draft.opened_on_behalf,
                    affected_person=draft.affected_person,
                    desired_outcome=draft.desired_outcome,
                    already_tried=draft.already_tried,
                    impact_scope=draft.impact_scope,
                    source_url=draft.source_url,
                )
                ticket.save()

                EventLog.objects.create(
                    ticket=ticket,
                    actor_id=actor_id,
                    action="created",
                    new_value=f"{ticket.pathway}|{ticket.status}|{ticket.urgency}",
                )

                logger.info("Created ticket TK-%09d (id=%s)", ref_num, ticket.id)
                return ticket_to_dto(ticket)

        except IntegrityError as exc:
            if attempt < max_attempts - 1:
                logger.warning(
                    "Reference number collision on attempt %d, retrying: %s",
                    attempt + 1, exc,
                )
                continue
            logger.error("Integrity error creating ticket after %d attempts: %s", max_attempts, exc)
            raise ConflictError(f"Ticket creation conflict: {exc}") from exc
        except DatabaseError as exc:
            logger.error("Database error creating ticket: %s", exc)
            raise WriteFailedError(f"Ticket creation failed: {exc}") from exc

    raise WriteFailedError("Ticket creation failed after maximum retry attempts.")


def get_ticket(ticket_id: UUID) -> TicketDetail:
    """Fetch a single ticket by primary key. Raises NotFoundError if missing.

    Always hydrates `TicketDetail.assignees`.
    """
    try:
        ticket = Ticket.objects.select_related(
            "requester", "organization", "assignee",
        ).get(pk=ticket_id)
    except Ticket.DoesNotExist:
        raise NotFoundError("Ticket", str(ticket_id))
    assignees = assignees_repo.list_assignees(ticket_id)
    return ticket_to_dto(ticket, assignees=assignees)


def get_ticket_by_ref(reference_number: int) -> TicketDetail:
    """Fetch a single ticket by reference number. Raises NotFoundError if missing.

    Always hydrates `TicketDetail.assignees`.
    """
    try:
        ticket = Ticket.objects.select_related(
            "requester", "organization", "assignee",
        ).get(reference_number=reference_number)
    except Ticket.DoesNotExist:
        raise NotFoundError("Ticket", f"ref={reference_number}")
    assignees = assignees_repo.list_assignees(ticket.id)
    return ticket_to_dto(ticket, assignees=assignees)


ALLOWED_ORDERINGS = frozenset({
    "created_at", "-created_at",
    "updated_at", "-updated_at",
    "reference_number", "-reference_number",
    "urgency", "-urgency",
    "status", "-status",
    "title", "-title",
    "pathway", "-pathway",
    "last_activity", "-last_activity",
    "due_date", "-due_date",
})

_URGENCY_RANK_ANNOTATION = Case(
    When(urgency="unset", then=Value(-1)),
    When(urgency="low", then=Value(0)),
    When(urgency="medium", then=Value(1)),
    When(urgency="high", then=Value(2)),
    When(urgency="critical", then=Value(3)),
    default=Value(-1),
    output_field=IntegerField(),
)


def _apply_urgency_ordering(qs, ordering: str):
    """Annotate and rewrite urgency ordering to use severity rank."""
    if ordering in ("urgency", "-urgency"):
        qs = qs.annotate(_urgency_rank=_URGENCY_RANK_ANNOTATION)
        return qs, ordering.replace("urgency", "_urgency_rank")
    return qs, ordering


def _apply_last_activity_ordering(qs, ordering: str):
    """Annotate with last_activity timestamp (max of comment/event created_at)."""
    if ordering in ("last_activity", "-last_activity"):
        qs = qs.annotate(
            _max_comment_at=Max("comments__created_at"),
            _max_event_at=Max("events__created_at"),
            _last_activity=Coalesce(
                Greatest("_max_comment_at", "_max_event_at"),
                "created_at",
            ),
        )
        return qs, ordering.replace("last_activity", "_last_activity")
    return qs, ordering


def _extract_ref_digits(search: str) -> int | None:
    """Extract reference number from search like 'TK-48291057' or '48291057'."""
    cleaned = search.strip().upper()
    if cleaned.startswith("TK-"):
        cleaned = cleaned[3:]
    return int(cleaned) if cleaned.isdigit() else None


def _build_search_q(search: str) -> Q:
    """Build multi-column search Q object — M2M-aware via subquery."""
    q = (
        Q(title__icontains=search)
        | Q(description__icontains=search)
        | Q(status__icontains=search)
        | Q(urgency__icontains=search)
        | Q(pathway__icontains=search)
        | Q(requester__first_name__icontains=search)
        | Q(requester__last_name__icontains=search)
        | Q(requester__email__icontains=search)
        | Q(organization__name__icontains=search)
    )
    # Subquery for assignee name/email — avoids M2M JOIN duplicates AND the
    # PostgreSQL DISTINCT/ORDER BY conflict with _apply_urgency_ordering annotations.
    matching_assignee_ticket_ids = TicketAssignee.objects.filter(
        Q(user__first_name__icontains=search)
        | Q(user__last_name__icontains=search)
        | Q(user__email__icontains=search)
    ).values_list("ticket_id", flat=True)
    q = q | Q(id__in=matching_assignee_ticket_ids)

    ref_digits = _extract_ref_digits(search)
    if ref_digits is not None:
        q = q | Q(reference_number=ref_digits)
    return q


def list_tickets(
    *,
    organization_id: UUID | None = None,
    requester_id: UUID | None = None,
    assignee_id: UUID | None = None,
    assignee_user_id: UUID | None = None,
    status: str | None = None,
    urgency: str | None = None,
    pathway: str | None = None,
    search: str | None = None,
    ordering: str = "-created_at",
    limit: int = 50,
    offset: int = 0,
    hide_resolved: bool = False,
    hide_cancelled: bool = False,
    with_assignees: bool = False,
) -> list[TicketDetail]:
    """
    List tickets with optional filters, ordering, and pagination.

    Returns a list of TicketDetail DTOs.
    """
    if ordering not in ALLOWED_ORDERINGS:
        logger.warning("Invalid ordering '%s' — falling back to '-created_at'", ordering)
        ordering = "-created_at"

    qs = Ticket.objects.select_related(
        "requester", "organization", "assignee",
    )

    if organization_id is not None:
        qs = qs.filter(organization_id=organization_id)
    if requester_id is not None:
        qs = qs.filter(requester_id=requester_id)
    if assignee_id is not None:
        qs = qs.filter(assignee_id=assignee_id)
    if assignee_user_id is not None:
        # M2M-aware filter via subquery (Phase 8) — avoids DISTINCT/ORDER BY conflict.
        assignee_ticket_ids = TicketAssignee.objects.filter(
            user_id=assignee_user_id
        ).values_list("ticket_id", flat=True)
        qs = qs.filter(id__in=assignee_ticket_ids)
    if status is not None:
        qs = qs.filter(status=status)
    if urgency is not None:
        qs = qs.filter(urgency=urgency)
    if pathway is not None:
        qs = qs.filter(pathway=pathway)
    if search:
        qs = qs.filter(_build_search_q(search))
    if hide_resolved and hide_cancelled:
        qs = qs.exclude(status="resolved")
    elif hide_resolved:
        qs = qs.exclude(status="resolved", resolution_type__in=["", "completed"])
    elif hide_cancelled:
        qs = qs.exclude(status="resolved", resolution_type="cancelled")

    qs, ordering = _apply_urgency_ordering(qs, ordering)
    qs, ordering = _apply_last_activity_ordering(qs, ordering)
    qs = qs.order_by(ordering)[offset : offset + limit]
    qs_list = list(qs)
    if with_assignees and qs_list:
        assignee_map = assignees_repo.get_assignee_map([t.id for t in qs_list])
        return [ticket_to_dto(t, assignees=assignee_map.get(t.id, [])) for t in qs_list]
    return [ticket_to_dto(t) for t in qs_list]


def list_tickets_for_user(
    *,
    user_id: UUID,
    user_email: str,
    organization_id: UUID | None = None,
    is_org_admin: bool = False,
    status: str | None = None,
    urgency: str | None = None,
    pathway: str | None = None,
    search: str | None = None,
    ordering: str = "-created_at",
    limit: int = 50,
    offset: int = 0,
    hide_resolved: bool = False,
    hide_cancelled: bool = False,
    with_assignees: bool = False,
    assignee_user_id: UUID | None = None,
) -> list[TicketDetail]:
    """
    List tickets visible to an end user.

    - is_org_admin + has org: all tickets from their organization
    - Otherwise: own tickets (requester) OR tickets they participate in
    """
    if ordering not in ALLOWED_ORDERINGS:
        ordering = "-created_at"

    qs = Ticket.objects.select_related("requester", "organization", "assignee")

    if is_org_admin and organization_id is not None:
        qs = qs.filter(organization_id=organization_id)
    else:
        participant_ticket_ids = list(
            TicketParticipant.objects.filter(
                email__iexact=user_email,
                is_active=True,
            ).values_list("ticket_id", flat=True)
        )
        qs = qs.filter(
            Q(requester_id=user_id) | Q(id__in=participant_ticket_ids)
        )

    if assignee_user_id is not None:
        # M2M-aware filter via subquery (Phase 8) — avoids DISTINCT/ORDER BY conflict.
        assignee_ticket_ids = TicketAssignee.objects.filter(
            user_id=assignee_user_id
        ).values_list("ticket_id", flat=True)
        qs = qs.filter(id__in=assignee_ticket_ids)
    if status is not None:
        qs = qs.filter(status=status)
    if urgency is not None:
        qs = qs.filter(urgency=urgency)
    if pathway is not None:
        qs = qs.filter(pathway=pathway)
    if search:
        qs = qs.filter(_build_search_q(search))
    if hide_resolved and hide_cancelled:
        qs = qs.exclude(status="resolved")
    elif hide_resolved:
        qs = qs.exclude(status="resolved", resolution_type__in=["", "completed"])
    elif hide_cancelled:
        qs = qs.exclude(status="resolved", resolution_type="cancelled")

    qs, ordering = _apply_urgency_ordering(qs, ordering)
    qs, ordering = _apply_last_activity_ordering(qs, ordering)
    qs = qs.order_by(ordering)[offset:offset + limit]
    qs_list = list(qs)
    if with_assignees and qs_list:
        assignee_map = assignees_repo.get_assignee_map([t.id for t in qs_list])
        return [ticket_to_dto(t, assignees=assignee_map.get(t.id, [])) for t in qs_list]
    return [ticket_to_dto(t) for t in qs_list]


def update_ticket(
    ticket_id: UUID,
    changes: dict,
    *,
    expected_updated_at: datetime | None = None,
) -> TicketDetail:
    """
    Update a ticket's fields. Only the keys present in `changes` are written.

    Raises NotFoundError if the ticket does not exist.
    Raises StaleUpdateError if expected_updated_at doesn't match (optimistic lock).
    Returns the updated TicketDetail DTO.
    """
    try:
        ticket = Ticket.objects.select_related(
            "requester", "organization", "assignee",
        ).get(pk=ticket_id)
    except Ticket.DoesNotExist:
        raise NotFoundError("Ticket", str(ticket_id))

    if expected_updated_at is not None and ticket.updated_at != expected_updated_at:
        raise StaleUpdateError()

    allowed_fields = {
        "title", "category", "subcategory", "subcategory_detail",
        "status", "urgency", "assignee_id", "ai_triage", "resolved_at",
        "service_line", "resolution_type", "triaged_at", "started_at", "due_date",
        "pathway",
    }

    updated = []
    for field, value in changes.items():
        if field not in allowed_fields:
            continue
        setattr(ticket, field, value)
        updated.append(field)

    if updated:
        try:
            ticket.save(update_fields=updated + ["updated_at"])
        except IntegrityError as exc:
            raise ConflictError(f"Ticket update conflict: {exc}") from exc

        # Re-fetch with select_related if FK fields changed (Django caches stale relations)
        if "assignee_id" in updated:
            ticket = Ticket.objects.select_related(
                "requester", "organization", "assignee",
            ).get(pk=ticket.pk)

    return ticket_to_dto(ticket)


def count_tickets(
    *,
    organization_id: UUID | None = None,
    requester_id: UUID | None = None,
    assignee_id: UUID | None = None,
    status: str | None = None,
    urgency: str | None = None,
    pathway: str | None = None,
    search: str | None = None,
    hide_resolved: bool = False,
    hide_cancelled: bool = False,
) -> int:
    """Count tickets matching filters (for pagination)."""
    qs = Ticket.objects.all()
    if organization_id is not None:
        qs = qs.filter(organization_id=organization_id)
    if requester_id is not None:
        qs = qs.filter(requester_id=requester_id)
    if assignee_id is not None:
        qs = qs.filter(assignee_id=assignee_id)
    if status is not None:
        qs = qs.filter(status=status)
    if urgency is not None:
        qs = qs.filter(urgency=urgency)
    if pathway is not None:
        qs = qs.filter(pathway=pathway)
    if search:
        qs = qs.filter(_build_search_q(search))
    if hide_resolved and hide_cancelled:
        qs = qs.exclude(status="resolved")
    elif hide_resolved:
        qs = qs.exclude(status="resolved", resolution_type__in=["", "completed"])
    elif hide_cancelled:
        qs = qs.exclude(status="resolved", resolution_type="cancelled")
    return qs.count()


def get_unread_counts(ticket_ids: list[UUID], user_id: UUID) -> dict[UUID, int]:
    """
    For each ticket in ticket_ids, return the count of comments created
    after the user's last_viewed_at on that ticket.

    Returns a dict mapping ticket_id -> unread count.
    Tickets with no participant row or no last_viewed_at get count 0
    (not "all unread" -- we only show unreads once they have visited).
    """
    if not ticket_ids:
        return {}

    # Get last_viewed_at for each ticket
    participant_rows = TicketParticipant.objects.filter(
        ticket_id__in=ticket_ids,
        user_id=user_id,
    ).values_list("ticket_id", "last_viewed_at")

    last_viewed_map = {}
    for tid, lva in participant_rows:
        if lva is not None:
            # Keep the latest if multiple rows exist
            if tid not in last_viewed_map or lva > last_viewed_map[tid]:
                last_viewed_map[tid] = lva

    result = {tid: 0 for tid in ticket_ids}

    # For tickets where user has viewed, count new comments
    for tid, lva in last_viewed_map.items():
        count = Comment.objects.filter(
            ticket_id=tid,
            created_at__gt=lva,
        ).exclude(comment_type="internal").exclude(comment_type="stacktrace").count()
        result[tid] = count

    return result


def get_last_activity_map(ticket_ids: list[UUID]) -> dict[UUID, datetime | None]:
    """
    For each ticket, return the timestamp of the most recent comment or event.

    Returns dict mapping ticket_id -> datetime (or None if no activity).
    """
    if not ticket_ids:
        return {}

    rows = Ticket.objects.filter(
        id__in=ticket_ids,
    ).annotate(
        _max_comment_at=Max("comments__created_at"),
        _max_event_at=Max("events__created_at"),
        _last_activity=Coalesce(
            Greatest("_max_comment_at", "_max_event_at"),
            "created_at",
        ),
    ).values_list("id", "_last_activity")

    return {tid: ts for tid, ts in rows}

def list_tickets_for_sla_check() -> list[TicketDetail]:
    """List all open tickets (not resolved) for SLA monitoring."""
    qs = Ticket.objects.select_related(
        "requester", "organization", "assignee",
    ).exclude(
        status="resolved",
    ).order_by("-created_at")
    return [ticket_to_dto(t) for t in qs]


def count_tickets_for_user(
    *,
    user_id: UUID,
    user_email: str,
    organization_id: UUID | None = None,
    is_org_admin: bool = False,
    status: str | None = None,
    urgency: str | None = None,
    pathway: str | None = None,
    search: str | None = None,
    hide_resolved: bool = False,
    hide_cancelled: bool = False,
) -> int:
    """Count tickets visible to an end user (for pagination)."""
    qs = Ticket.objects.all()

    if is_org_admin and organization_id is not None:
        qs = qs.filter(organization_id=organization_id)
    else:
        participant_ticket_ids = list(
            TicketParticipant.objects.filter(
                email__iexact=user_email,
                is_active=True,
            ).values_list("ticket_id", flat=True)
        )
        qs = qs.filter(
            Q(requester_id=user_id) | Q(id__in=participant_ticket_ids)
        )

    if status is not None:
        qs = qs.filter(status=status)
    if urgency is not None:
        qs = qs.filter(urgency=urgency)
    if pathway is not None:
        qs = qs.filter(pathway=pathway)
    if search:
        qs = qs.filter(_build_search_q(search))
    if hide_resolved and hide_cancelled:
        qs = qs.exclude(status="resolved")
    elif hide_resolved:
        qs = qs.exclude(status="resolved", resolution_type__in=["", "completed"])
    elif hide_cancelled:
        qs = qs.exclude(status="resolved", resolution_type="cancelled")
    return qs.count()
