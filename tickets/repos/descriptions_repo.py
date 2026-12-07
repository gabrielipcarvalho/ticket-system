"""
Description version repository — editing and versioning for ticket descriptions.

All ORM access is encapsulated here. Callers receive only Pydantic DTOs.
"""

from __future__ import annotations

import logging
from datetime import datetime
from uuid import UUID

from django.db import transaction
from django.db.models import Max

from tickets.models import DescriptionVersion, Ticket
from tickets.repos.errors import NotFoundError, StaleUpdateError
from tickets.repos.mappers import description_version_to_detail, ticket_to_dto
from tickets.types.repo_dto import DescriptionVersionDetail, TicketDetail

logger = logging.getLogger(__name__)


def edit_description(
    ticket_id: UUID,
    new_description: str,
    editor_id: UUID,
    *,
    expected_updated_at: datetime | None = None,
) -> TicketDetail:
    """
    Edit a ticket's description with versioning.

    Creates a DescriptionVersion with the CURRENT description BEFORE updating.
    Uses select_for_update for concurrency safety.
    Raises NotFoundError if the ticket does not exist.
    Raises StaleUpdateError if expected_updated_at does not match.
    """
    with transaction.atomic():
        # select_for_update without select_related to avoid PG outer join issue
        try:
            ticket = (
                Ticket.objects.select_for_update()
                .get(pk=ticket_id)
            )
        except Ticket.DoesNotExist:
            raise NotFoundError("Ticket", str(ticket_id))

        # Optimistic locking check
        if expected_updated_at is not None and ticket.updated_at != expected_updated_at:
            raise StaleUpdateError(
                "This ticket was modified by another user. Please refresh and try again."
            )

        # Compute next version number
        current_max = DescriptionVersion.objects.filter(
            ticket_id=ticket_id,
        ).aggregate(max_v=Max("version_number"))["max_v"]
        next_version = (current_max or 0) + 1

        # Create version snapshot BEFORE updating
        DescriptionVersion.objects.create(
            ticket_id=ticket_id,
            version_number=next_version,
            body=ticket.description,
            edited_by_id=editor_id,
        )

        # Update description
        ticket.description = new_description
        ticket.save(update_fields=["description", "updated_at"])

    # Re-fetch with select_related for the mapper (outside the lock)
    ticket = Ticket.objects.select_related(
        "requester", "organization", "assignee",
    ).get(pk=ticket_id)
    logger.info("Edited description for ticket %s (version %d)", ticket_id, next_version)
    return ticket_to_dto(ticket)


def list_description_versions(ticket_id: UUID) -> list[DescriptionVersionDetail]:
    """List all description version snapshots for a ticket, ordered by version number."""
    qs = (
        DescriptionVersion.objects.filter(ticket_id=ticket_id)
        .select_related("edited_by")
        .order_by("version_number")
    )
    return [description_version_to_detail(v) for v in qs]


def has_versions(ticket_id: UUID) -> bool:
    """Check whether a ticket has any description version history."""
    return DescriptionVersion.objects.filter(ticket_id=ticket_id).exists()
