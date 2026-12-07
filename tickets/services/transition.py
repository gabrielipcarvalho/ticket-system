"""
Pure service: enforce ticket lifecycle transitions.

No I/O. No database. No Django ORM. Deterministic.
The state machine is defined in tickets/constants/status.py.
"""

from __future__ import annotations

from uuid import UUID

from tickets.constants.status import TicketStatus, get_valid_transitions
from tickets.types.dto import EventEntry, TransitionInput, TransitionResult
from tickets.types.errors import InvalidTransitionError


def transition(
    input: TransitionInput,
    *,
    category: str = "",
    assignee_id: UUID | None = None,
) -> TransitionResult:
    """
    Attempt a status transition with precondition checks.

    Preconditions:
    - triage: ticket must have a category (classified)
    - start: ticket must have an assignee

    Returns TransitionResult on success.
    Raises InvalidTransitionError if the action is not valid
    for the current status or preconditions are not met.
    """
    try:
        current = TicketStatus(input.current_status)
    except ValueError:
        raise InvalidTransitionError(input.current_status, input.action)

    valid = get_valid_transitions(current)
    target = valid.get(input.action)

    if target is None:
        raise InvalidTransitionError(input.current_status, input.action)

    # Precondition: triage requires classification
    if input.action == "triage" and not category:
        raise InvalidTransitionError(
            input.current_status, input.action,
            message="Ticket must be classified before triage.",
        )

    # Precondition: start requires assignment
    if input.action == "start" and assignee_id is None:
        raise InvalidTransitionError(
            input.current_status, input.action,
            message="Ticket must have an assignee before starting work.",
        )

    return TransitionResult(
        old_status=current.value,
        new_status=target.value,
        action=input.action,
    )


def make_transition_event(result: TransitionResult) -> EventEntry:
    """Produce an EventEntry describing a status transition."""
    return EventEntry(
        action="transitioned",
        old_value=result.old_status,
        new_value=result.new_status,
        metadata={"trigger_action": result.action},
    )
