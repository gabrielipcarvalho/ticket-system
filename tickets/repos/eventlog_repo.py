"""
EventLog repository — append-only audit trail operations.

All ORM access is encapsulated here. Callers receive only Pydantic DTOs.
"""

from __future__ import annotations

import logging
from uuid import UUID

from tickets.models import EventLog
from tickets.repos.mappers import eventlog_to_dto
from tickets.types.dto import EventEntry
from tickets.types.repo_dto import EventLogDetail

logger = logging.getLogger(__name__)


def log_event(
    *,
    ticket_id: UUID,
    event: EventEntry,
    actor_id: UUID | None = None,
) -> EventLogDetail:
    """
    Persist an event log entry for a ticket.

    Accepts an EventEntry DTO (from the pure services) and returns
    an EventLogDetail DTO with the persisted record's metadata.
    """
    entry = EventLog.objects.create(
        ticket_id=ticket_id,
        actor_id=actor_id,
        action=event.action,
        old_value=event.old_value,
        new_value=event.new_value,
        metadata=event.metadata,
    )
    logger.info("Logged event '%s' on ticket %s", event.action, ticket_id)
    return eventlog_to_dto(entry)


def list_events(ticket_id: UUID) -> list[EventLogDetail]:
    """List all events for a ticket, ordered chronologically."""
    qs = EventLog.objects.filter(ticket_id=ticket_id).order_by("created_at")
    return [eventlog_to_dto(e) for e in qs]
