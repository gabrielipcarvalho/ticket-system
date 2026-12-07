"""
Pure unit tests for NotificationPayload and NotificationRecipient DTOs.

No database required — these are Pydantic model tests.
"""

import pytest
from pydantic import ValidationError

from tickets.types.notification_dto import NotificationPayload, NotificationRecipient


def _make_payload(**overrides):
    """Build a valid NotificationPayload with sensible defaults."""
    defaults = {
        "event_type": "ticket_created",
        "ticket_reference": "TK-00000042",
        "ticket_title": "Test ticket",
        "ticket_url": "https://support.example.com/tickets/detail/42/",
        "requester_name": "Alice Test",
        "requester_email": "alice@example.com",
        "recipients": [
            NotificationRecipient(email="alice@example.com", name="Alice"),
        ],
    }
    defaults.update(overrides)
    return NotificationPayload(**defaults)


class TestNotificationPayloadValid:

    def test_valid_payload_all_fields(self):
        payload = _make_payload(
            event_type="status_changed",
            organization_name="Test Corp",
            old_status="new",
            new_status="triaged",
            assignee_name="Bob Staff",
            assignee_email="bob@example.com",
        )
        assert payload.event_type == "status_changed"
        assert payload.organization_name == "Test Corp"
        assert payload.old_status == "new"
        assert payload.new_status == "triaged"

    def test_valid_payload_minimal_fields(self):
        payload = _make_payload()
        assert payload.event_type == "ticket_created"
        assert payload.organization_name == ""
        assert payload.old_status == ""
        assert payload.new_status == ""


class TestNotificationPayloadEventTypes:

    @pytest.mark.parametrize(
        "event_type",
        [
            "ticket_created",
            "ticket_assigned",
            "status_changed",
            "ticket_resolved",
            "on_behalf_created",
            "comment_added",
        ],
    )
    def test_all_event_types_accepted(self, event_type):
        extra = {}
        if event_type == "ticket_assigned":
            extra["assignee_name"] = "Staff Member"
        elif event_type == "status_changed":
            extra["old_status"] = "new"
            extra["new_status"] = "triaged"
        elif event_type == "on_behalf_created":
            extra["organization_name"] = "Test Corp"
        elif event_type == "comment_added":
            extra["comment_author_name"] = "Alice Test"
        payload = _make_payload(event_type=event_type, **extra)
        assert payload.event_type == event_type


class TestNotificationPayloadInvalid:

    def test_invalid_event_type_rejected(self):
        with pytest.raises(ValidationError, match="Invalid event_type"):
            _make_payload(event_type="invalid_event")

    def test_ticket_assigned_without_assignee_name_raises(self):
        with pytest.raises(ValidationError, match="assignee_name is required"):
            _make_payload(event_type="ticket_assigned", assignee_name="")

    def test_status_changed_without_old_status_raises(self):
        with pytest.raises(ValidationError, match="old_status is required"):
            _make_payload(
                event_type="status_changed",
                old_status="",
                new_status="triaged",
            )

    def test_status_changed_without_new_status_raises(self):
        with pytest.raises(ValidationError, match="new_status is required"):
            _make_payload(
                event_type="status_changed",
                old_status="new",
                new_status="",
            )

    def test_on_behalf_created_without_organization_name_raises(self):
        with pytest.raises(ValidationError, match="organization_name is required"):
            _make_payload(event_type="on_behalf_created", organization_name="")

    def test_comment_added_without_author_name_raises(self):
        with pytest.raises(ValidationError, match="comment_author_name is required"):
            _make_payload(event_type="comment_added", comment_author_name="")


class TestNotificationPayloadFrozen:

    def test_frozen_prevents_mutation(self):
        payload = _make_payload()
        with pytest.raises(ValidationError):
            payload.event_type = "ticket_resolved"


class TestNotificationRecipient:

    def test_recipient_defaults(self):
        r = NotificationRecipient(email="test@example.com")
        assert r.name == ""
        assert r.unsubscribe_url == ""

    def test_recipient_frozen(self):
        r = NotificationRecipient(email="test@example.com")
        with pytest.raises(ValidationError):
            r.email = "other@example.com"
