"""Pure unit tests for tickets.services.suggestion_transitions.

Zero DB. Zero Django fixtures. Just the pure service under test.
"""

import pytest

from tickets.services.suggestion_transitions import (
    InvalidSuggestionTransitionError,
    is_terminal,
    validate_transition,
    will_clear_votes,
)


def test_open_to_planning_allowed():
    validate_transition("open", "planning")


def test_open_to_declined_allowed():
    validate_transition("open", "declined")


def test_open_to_in_progress_rejected():
    with pytest.raises(InvalidSuggestionTransitionError):
        validate_transition("open", "in_progress")


def test_open_to_shipped_rejected():
    with pytest.raises(InvalidSuggestionTransitionError):
        validate_transition("open", "shipped")


def test_planning_to_in_progress_allowed():
    validate_transition("planning", "in_progress")


def test_planning_to_open_backtrack_allowed():
    validate_transition("planning", "open")


def test_in_progress_to_shipped_allowed():
    validate_transition("in_progress", "shipped")


def test_in_progress_to_planning_backtrack_allowed():
    validate_transition("in_progress", "planning")


def test_declined_to_open_reopen_allowed():
    validate_transition("declined", "open")


def test_shipped_is_terminal_no_transitions_out():
    assert is_terminal("shipped") is True
    for target in ("open", "planning", "in_progress", "declined", "shipped"):
        with pytest.raises(InvalidSuggestionTransitionError):
            validate_transition("shipped", target)


def test_same_status_transition_rejected():
    with pytest.raises(InvalidSuggestionTransitionError):
        validate_transition("open", "open")


def test_will_clear_votes_only_when_leaving_open():
    assert will_clear_votes("open", "planning") is True
    assert will_clear_votes("open", "declined") is True
    assert will_clear_votes("planning", "open") is False
    assert will_clear_votes("declined", "open") is False
    assert will_clear_votes("open", "open") is False
    assert will_clear_votes("planning", "in_progress") is False
