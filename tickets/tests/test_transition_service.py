"""
Unit tests for the transition pure service.

No database. No Django ORM. Pure function tests.
"""

import uuid

import pytest

from tickets.constants.status import TicketStatus
from tickets.services.transition import make_transition_event, transition
from tickets.types.dto import TransitionInput, TransitionResult
from tickets.types.errors import InvalidTransitionError


class TestTransition:
    """Tests for the transition service."""

    def test_new_to_triaged(self):
        result = transition(TransitionInput(
            current_status=TicketStatus.NEW.value,
            action="triage",
        ), category="product_bug")
        assert result.old_status == TicketStatus.NEW.value
        assert result.new_status == TicketStatus.TRIAGED.value
        assert result.action == "triage"

    def test_triaged_to_in_progress(self):
        result = transition(TransitionInput(
            current_status=TicketStatus.TRIAGED.value,
            action="start",
        ), assignee_id=uuid.uuid4())
        assert result.new_status == TicketStatus.IN_PROGRESS.value

    def test_in_progress_to_resolved(self):
        result = transition(TransitionInput(
            current_status=TicketStatus.IN_PROGRESS.value,
            action="resolve",
        ))
        assert result.new_status == TicketStatus.RESOLVED.value

    def test_reopen_from_resolved(self):
        result = transition(TransitionInput(
            current_status=TicketStatus.RESOLVED.value,
            action="reopen",
        ))
        assert result.new_status == TicketStatus.IN_PROGRESS.value

    def test_back_to_triage_from_in_progress(self):
        result = transition(TransitionInput(
            current_status=TicketStatus.IN_PROGRESS.value,
            action="back_to_triage",
        ))
        assert result.new_status == TicketStatus.TRIAGED.value

    def test_invalid_action_raises(self):
        with pytest.raises(InvalidTransitionError) as exc_info:
            transition(TransitionInput(
                current_status=TicketStatus.NEW.value,
                action="resolve",
            ))
        assert exc_info.value.current_status == TicketStatus.NEW.value
        assert exc_info.value.action == "resolve"

    def test_invalid_status_raises(self):
        with pytest.raises(InvalidTransitionError):
            transition(TransitionInput(
                current_status="nonexistent_status",
                action="triage",
            ))

    def test_cannot_triage_resolved(self):
        with pytest.raises(InvalidTransitionError):
            transition(TransitionInput(
                current_status=TicketStatus.RESOLVED.value,
                action="triage",
            ))

    def test_cannot_start_new(self):
        with pytest.raises(InvalidTransitionError):
            transition(TransitionInput(
                current_status=TicketStatus.NEW.value,
                action="start",
            ))


class TestMakeTransitionEvent:
    """Tests for the make_transition_event helper."""

    def test_produces_correct_event_entry(self):
        result = TransitionResult(
            old_status="new",
            new_status="triaged",
            action="triage",
        )
        event = make_transition_event(result)

        assert event.action == "transitioned"
        assert event.old_value == "new"
        assert event.new_value == "triaged"
        assert event.metadata == {"trigger_action": "triage"}


class TestFullLifecycle:
    """End-to-end lifecycle test (4 states, no CLOSED)."""

    def test_happy_path_lifecycle(self):
        steps = [
            ("new", "triage", "triaged", {"category": "product_bug"}),
            ("triaged", "start", "in_progress", {"assignee_id": uuid.uuid4()}),
            ("in_progress", "resolve", "resolved", {}),
        ]
        current = "new"
        for expected_from, action, expected_to, kwargs in steps:
            assert current == expected_from
            result = transition(TransitionInput(current_status=current, action=action), **kwargs)
            assert result.new_status == expected_to
            current = result.new_status
        assert current == TicketStatus.RESOLVED.value
