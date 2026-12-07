"""
Unit tests for the create_ticket pure service.

No database. No Django ORM. Pure function tests.
"""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from tickets.constants.pathways import Pathway
from tickets.constants.status import TicketStatus
from tickets.constants.urgency import Urgency
from tickets.services.create_ticket import create_ticket
from tickets.types.dto import CreateTicketInput
from tickets.types.errors import UnsupportedPathwayError


class TestCreateTicket:
    """Tests for create_ticket service."""

    def _make_input(self, **overrides) -> CreateTicketInput:
        defaults = {
            "title": "Cannot access shared drive",
            "description": "Getting permission denied when accessing the S: drive.",
            "pathway": Pathway.ISSUE.value,
            "requester_id": uuid4(),
            "organization_id": uuid4(),
            "affected_person": "Fixture Test User",
            "desired_outcome": "Fixture default desired outcome",
            "already_tried": "Nothing yet",
            "impact_scope": "unknown",
            "source_url": "",
        }
        defaults.update(overrides)
        return CreateTicketInput(**defaults)

    def test_valid_issue_creates_draft(self):
        inp = self._make_input()
        draft = create_ticket(inp)

        assert draft.title == "Cannot access shared drive"
        assert draft.status == TicketStatus.NEW.value
        assert draft.urgency == Urgency.UNSET.value
        assert draft.pathway == Pathway.ISSUE.value
        assert draft.requester_id == inp.requester_id
        assert draft.organization_id == inp.organization_id

    def test_service_line_passes_through(self):
        """service_line from input appears in the draft output."""
        inp = self._make_input(service_line="product")
        draft = create_ticket(inp)
        assert draft.service_line == "product"

    def test_empty_service_line_default(self):
        """service_line defaults to empty string."""
        inp = self._make_input()
        draft = create_ticket(inp)
        assert draft.service_line == ""

    def test_all_pathways_produce_valid_drafts(self):
        for pathway in Pathway:
            inp = self._make_input(pathway=pathway.value)
            draft = create_ticket(inp)
            assert draft.status == TicketStatus.NEW.value
            assert draft.pathway == pathway.value

    def test_unsupported_pathway_raises(self):
        inp = self._make_input(pathway="teleportation")
        with pytest.raises(UnsupportedPathwayError) as exc_info:
            create_ticket(inp)
        assert "teleportation" in str(exc_info.value)

    def test_title_is_stripped(self):
        inp = self._make_input(title="  Whitespace title  ")
        draft = create_ticket(inp)
        assert draft.title == "Whitespace title"

    def test_description_is_stripped(self):
        inp = self._make_input(description="  Leading and trailing spaces  ")
        draft = create_ticket(inp)
        assert draft.description == "Leading and trailing spaces"

    def test_opened_on_behalf_flag_passes_through(self):
        inp = self._make_input(opened_on_behalf=True)
        draft = create_ticket(inp)
        assert draft.opened_on_behalf is True

    def test_organization_id_none_allowed(self):
        inp = self._make_input(organization_id=None)
        draft = create_ticket(inp)
        assert draft.organization_id is None


class TestCreateTicketInputValidation:
    """Tests for CreateTicketInput Pydantic validation."""

    def test_blank_title_rejected(self):
        with pytest.raises(ValidationError):
            CreateTicketInput(
                title="   ",
                description="Valid description here.",
                pathway="issue",
                requester_id=uuid4(),
            )

    def test_short_title_rejected(self):
        with pytest.raises(ValidationError):
            CreateTicketInput(
                title="Hi",
                description="Valid description here.",
                pathway="issue",
                requester_id=uuid4(),
            )

    def test_short_description_rejected(self):
        with pytest.raises(ValidationError):
            CreateTicketInput(
                title="Valid title here",
                description="Short",
                pathway="issue",
                requester_id=uuid4(),
            )

    def test_missing_requester_id_rejected(self):
        with pytest.raises(ValidationError):
            CreateTicketInput(
                title="Valid title here",
                description="Valid description here.",
                pathway="issue",
            )
