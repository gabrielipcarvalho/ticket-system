"""
Unit tests for Intake v2 structured-context field validation on CreateTicketInput.

No database. No Django ORM. Pure function tests.
Complements tickets/tests/test_create_ticket_service.py by exhaustively
covering the 5 Phase-1/Phase-3 fields.
"""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from tickets.constants.pathways import Pathway
from tickets.services.create_ticket import create_ticket
from tickets.types.dto import CreateTicketInput


def _base_payload(**overrides) -> dict:
    payload = {
        "title": "Cannot access shared drive",
        "description": "Getting permission denied when accessing the S: drive.",
        "pathway": Pathway.ISSUE.value,
        "requester_id": uuid4(),
        "organization_id": uuid4(),
        "affected_person": "John Smith (ID: 12345)",
        "desired_outcome": "Restore access to the shared drive for John",
        "already_tried": "Restarted the laptop and re-signed in",
        "impact_scope": "one",
        "source_url": "",
    }
    payload.update(overrides)
    return payload


class TestCreateTicketInputIntakeV2:
    """Strict DTO validation of the 5 new fields."""

    def test_requires_affected_person(self):
        payload = _base_payload()
        del payload["affected_person"]
        with pytest.raises(ValidationError):
            CreateTicketInput(**payload)

    def test_requires_desired_outcome(self):
        payload = _base_payload()
        del payload["desired_outcome"]
        with pytest.raises(ValidationError):
            CreateTicketInput(**payload)

    def test_requires_already_tried(self):
        payload = _base_payload()
        del payload["already_tried"]
        with pytest.raises(ValidationError):
            CreateTicketInput(**payload)

    def test_requires_impact_scope(self):
        payload = _base_payload()
        del payload["impact_scope"]
        with pytest.raises(ValidationError):
            CreateTicketInput(**payload)

    def test_rejects_invalid_impact_scope(self):
        with pytest.raises(ValidationError):
            CreateTicketInput(**_base_payload(impact_scope="bogus"))

    @pytest.mark.parametrize("value", ["one", "several", "everyone", "unknown"])
    def test_accepts_all_valid_impact_scopes(self, value):
        inp = CreateTicketInput(**_base_payload(impact_scope=value))
        assert inp.impact_scope == value

    def test_accepts_nothing_yet_already_tried(self):
        inp = CreateTicketInput(**_base_payload(already_tried="Nothing yet"))
        assert inp.already_tried == "Nothing yet"

    def test_source_url_optional_empty(self):
        inp = CreateTicketInput(**_base_payload(source_url=""))
        assert inp.source_url == ""

    def test_source_url_accepts_free_text(self):
        inp = CreateTicketInput(**_base_payload(source_url="the dashboard"))
        assert inp.source_url == "the dashboard"

    def test_strips_whitespace_on_text_fields(self):
        inp = CreateTicketInput(**_base_payload(
            affected_person="  John Smith  ",
            desired_outcome="  Fix the thing please  ",
            already_tried="  nothing  ",
            source_url="  https://x.example.net  ",
        ))
        assert inp.affected_person == "John Smith"
        assert inp.desired_outcome == "Fix the thing please"
        assert inp.already_tried == "nothing"
        assert inp.source_url == "https://x.example.net"

    def test_rejects_whitespace_only_required_fields(self):
        with pytest.raises(ValidationError):
            CreateTicketInput(**_base_payload(affected_person="   "))
        with pytest.raises(ValidationError):
            CreateTicketInput(**_base_payload(desired_outcome="     "))
        with pytest.raises(ValidationError):
            CreateTicketInput(**_base_payload(already_tried="  \t  "))


class TestCreateTicketServiceIntakeV2:
    """Service output carries all 5 fields into TicketDraft."""

    def test_draft_carries_all_new_fields(self):
        inp = CreateTicketInput(**_base_payload(
            affected_person="Alice",
            desired_outcome="Restore alice@corp.example.com mailbox",
            already_tried="Checked spam folder",
            impact_scope="several",
            source_url="https://mail.corp.example.com",
        ))
        draft = create_ticket(inp)
        assert draft.affected_person == "Alice"
        assert draft.desired_outcome == "Restore alice@corp.example.com mailbox"
        assert draft.already_tried == "Checked spam folder"
        assert draft.impact_scope == "several"
        assert draft.source_url == "https://mail.corp.example.com"
