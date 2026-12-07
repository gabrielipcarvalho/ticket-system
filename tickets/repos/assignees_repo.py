"""Multi-assignee repository.

`Ticket.assignee` is treated as a denormalized "primary" cache that always equals the
most-recently-added active assignee. ONLY this module writes to that cache (after
Phase 4). The select_for_update + atomic transaction pattern serializes concurrent
writes on the same ticket.
"""

from __future__ import annotations

import logging
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from tickets.constants.assignment import MAX_ASSIGNEES_PER_TICKET
from tickets.models import Ticket, TicketAssignee
from tickets.repos.errors import ConflictError, NotFoundError
from tickets.repos.mappers import assignee_to_dto
from tickets.types.repo_dto import AssigneeInfo

logger = logging.getLogger(__name__)


def add_assignee(
    *,
    ticket_id: UUID,
    user_id: UUID,
    assigned_by_id: UUID | None = None,
) -> AssigneeInfo:
    """Add an assignee. Updates Ticket.assignee_id cache atomically.

    Raises:
        NotFoundError: ticket does not exist.
        ConflictError: user is already assigned to this ticket.
        ValueError: cap (MAX_ASSIGNEES_PER_TICKET) would be exceeded.
    """
    with transaction.atomic():
        ticket = Ticket.objects.select_for_update().filter(pk=ticket_id).first()
        if ticket is None:
            raise NotFoundError("Ticket", str(ticket_id))

        existing = TicketAssignee.objects.filter(
            ticket_id=ticket_id, user_id=user_id,
        ).exists()
        if existing:
            raise ConflictError(
                f"User {user_id} already assigned to ticket {ticket_id}"
            )

        current_count = TicketAssignee.objects.filter(ticket_id=ticket_id).count()
        if current_count + 1 > MAX_ASSIGNEES_PER_TICKET:
            raise ValueError(
                f"Maximum {MAX_ASSIGNEES_PER_TICKET} assignees per ticket reached"
            )

        row = TicketAssignee.objects.create(
            ticket_id=ticket_id,
            user_id=user_id,
            assigned_by_id=assigned_by_id,
            assigned_at=timezone.now(),
        )

        # Update denormalized cache to the most-recently-added (this row).
        Ticket.objects.filter(pk=ticket_id).update(assignee_id=user_id)

    # Re-fetch with select_related for DTO mapping (mirrors comments_repo pattern).
    row = TicketAssignee.objects.select_related("user").get(pk=row.pk)
    logger.info("Added assignee %s to ticket %s", user_id, ticket_id)
    return assignee_to_dto(row)


def remove_assignee(*, ticket_id: UUID, user_id: UUID) -> None:
    """Remove an assignee. Updates Ticket.assignee_id cache atomically.

    Raises:
        NotFoundError: assignment row not found.
    """
    with transaction.atomic():
        ticket = Ticket.objects.select_for_update().filter(pk=ticket_id).first()
        if ticket is None:
            raise NotFoundError("Ticket", str(ticket_id))

        row = TicketAssignee.objects.filter(
            ticket_id=ticket_id, user_id=user_id,
        ).first()
        if row is None:
            raise NotFoundError(
                "TicketAssignee", f"ticket={ticket_id}, user={user_id}"
            )
        row.delete()

        # If the removed user was the cached primary, repoint the cache to the
        # most-recently-added remaining assignee, else NULL.
        if ticket.assignee_id == user_id:
            next_row = (
                TicketAssignee.objects
                .filter(ticket_id=ticket_id)
                .order_by("-assigned_at")
                .first()
            )
            new_cache = next_row.user_id if next_row else None
            Ticket.objects.filter(pk=ticket_id).update(assignee_id=new_cache)

    logger.info("Removed assignee %s from ticket %s", user_id, ticket_id)


def list_assignees(ticket_id: UUID) -> list[AssigneeInfo]:
    """Return all assignees for a ticket, ordered by assigned_at."""
    rows = (
        TicketAssignee.objects
        .select_related("user")
        .filter(ticket_id=ticket_id)
        .order_by("assigned_at")
    )
    return [assignee_to_dto(r) for r in rows]


def get_assignee_map(ticket_ids: list[UUID]) -> dict[UUID, list[AssigneeInfo]]:
    """Batch-fetch assignees for many tickets — single query, no N+1.

    Returns dict keyed by EVERY input ticket_id (empty list for tickets with no
    assignees), so callers don't need to handle KeyError.
    """
    out: dict[UUID, list[AssigneeInfo]] = {tid: [] for tid in ticket_ids}
    rows = (
        TicketAssignee.objects
        .select_related("user")
        .filter(ticket_id__in=ticket_ids)
        .order_by("assigned_at")
    )
    for row in rows:
        out[row.ticket_id].append(assignee_to_dto(row))  # pre-populated; no setdefault needed
    return out


def count_assignees(ticket_id: UUID) -> int:
    """Return the count of active assignees for a ticket."""
    return TicketAssignee.objects.filter(ticket_id=ticket_id).count()
