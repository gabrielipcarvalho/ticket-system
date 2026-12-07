"""SuggestionEvent repository — immutable audit trail."""

from __future__ import annotations

from uuid import UUID

from tickets.models import SuggestionEvent
from tickets.repos.mappers import suggestion_event_to_detail
from tickets.types.repo_dto import SuggestionEventDetail


def log_event(
    *,
    suggestion_id: UUID,
    actor_id: UUID | None,
    action: str,
    old_value: str = "",
    new_value: str = "",
    metadata: dict | None = None,
) -> SuggestionEventDetail:
    """Persist a new SuggestionEvent row and return its DTO."""
    event = SuggestionEvent.objects.create(
        suggestion_id=suggestion_id,
        actor_id=actor_id,
        action=action,
        old_value=old_value,
        new_value=new_value,
        metadata=metadata,
    )
    return suggestion_event_to_detail(event)


def list_events(suggestion_id: UUID) -> list[SuggestionEventDetail]:
    """Return all events for a suggestion, chronologically ordered."""
    events = (
        SuggestionEvent.objects
        .filter(suggestion_id=suggestion_id)
        .select_related("actor")
        .order_by("created_at")
    )
    return [
        suggestion_event_to_detail(
            e,
            actor_name=(e.actor.full_name if e.actor else ""),
        )
        for e in events
    ]
