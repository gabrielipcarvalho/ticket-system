"""
Pure service: validate suggestion status transitions.

Zero Django imports. Uses only constants.
"""

from tickets.constants.suggestion_status import VALID_SUGGESTION_TRANSITIONS


class InvalidSuggestionTransitionError(Exception):
    def __init__(self, current: str, target: str):
        self.current = current
        self.target = target
        valid = sorted(VALID_SUGGESTION_TRANSITIONS.get(current, frozenset()))
        super().__init__(
            f"Cannot transition from '{current}' to '{target}'. "
            f"Valid transitions: {valid}"
        )


def validate_transition(current_status: str, new_status: str) -> None:
    """Raise InvalidSuggestionTransitionError if transition is invalid."""
    if current_status == new_status:
        raise InvalidSuggestionTransitionError(current_status, new_status)
    valid = VALID_SUGGESTION_TRANSITIONS.get(current_status, frozenset())
    if new_status not in valid:
        raise InvalidSuggestionTransitionError(current_status, new_status)


def is_terminal(status: str) -> bool:
    """Return True if status has no valid outgoing transitions."""
    return status == "shipped"


def will_clear_votes(current_status: str, new_status: str) -> bool:
    """Return True if the transition will clear all votes on the suggestion."""
    return current_status == "open" and new_status != "open"
