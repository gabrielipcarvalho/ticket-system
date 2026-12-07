"""Suggestion status definitions and transition rules."""

from django.db import models


class SuggestionStatus(models.TextChoices):
    OPEN = "open", "Open"
    PLANNING = "planning", "Planning"
    IN_PROGRESS = "in_progress", "In Progress"
    SHIPPED = "shipped", "Shipped"
    DECLINED = "declined", "Declined"


VALID_SUGGESTION_TRANSITIONS: dict[str, frozenset[str]] = {
    "open":        frozenset({"planning", "declined"}),
    "planning":    frozenset({"in_progress", "open"}),
    "in_progress": frozenset({"shipped", "planning"}),
    "declined":    frozenset({"open"}),
    "shipped":     frozenset(),
}


def get_valid_suggestion_transitions(current: str) -> frozenset[str]:
    return VALID_SUGGESTION_TRANSITIONS.get(current, frozenset())


def is_terminal_status(status: str) -> bool:
    return status == SuggestionStatus.SHIPPED.value
