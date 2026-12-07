"""
Integration tests for tickets/repos/descriptions_repo.py

DB-backed tests — requires @pytest.mark.django_db.
"""

import uuid

import pytest
from django.utils import timezone

from tickets.models import DescriptionVersion, Ticket
from tickets.repos import descriptions_repo
from tickets.repos.errors import NotFoundError, StaleUpdateError


@pytest.fixture
def ticket(org, user):
    """Create a basic ticket for testing."""
    return Ticket.objects.create(
        reference_number=99990002,
        title="Desc Test Ticket",
        description="Original description",
        pathway="issue",
        status="new",
        urgency="medium",
        requester=user,
        organization=org,
    )


@pytest.mark.django_db
class TestEditDescription:
    """Tests for descriptions_repo.edit_description()."""

    def test_edit_creates_version(self, ticket, staff_user):
        """Editing creates a DescriptionVersion with the old description."""
        result = descriptions_repo.edit_description(
            ticket.id, "New description", staff_user.id,
        )
        assert result.description == "New description"
        versions = descriptions_repo.list_description_versions(ticket.id)
        assert len(versions) == 1
        assert versions[0].version_number == 1
        assert versions[0].body == "Original description"
        assert versions[0].edited_by_id == staff_user.id

    def test_stale_update_raises(self, ticket, staff_user):
        """StaleUpdateError raised when expected_updated_at does not match."""
        old_time = timezone.now().replace(year=2020)
        with pytest.raises(StaleUpdateError):
            descriptions_repo.edit_description(
                ticket.id, "New", staff_user.id, expected_updated_at=old_time,
            )

    def test_nonexistent_ticket_raises(self, staff_user):
        """NotFoundError raised for nonexistent ticket."""
        with pytest.raises(NotFoundError):
            descriptions_repo.edit_description(
                uuid.uuid4(), "New", staff_user.id,
            )


@pytest.mark.django_db
class TestListDescriptionVersions:
    """Tests for descriptions_repo.list_description_versions()."""

    def test_no_versions_returns_empty(self, ticket):
        """No versions returns empty list."""
        versions = descriptions_repo.list_description_versions(ticket.id)
        assert versions == []

    def test_multiple_versions_ordered(self, ticket, staff_user):
        """Multiple versions ordered by version_number."""
        descriptions_repo.edit_description(ticket.id, "V2", staff_user.id)
        descriptions_repo.edit_description(ticket.id, "V3", staff_user.id)
        versions = descriptions_repo.list_description_versions(ticket.id)
        assert len(versions) == 2
        assert versions[0].version_number == 1
        assert versions[0].body == "Original description"
        assert versions[1].version_number == 2
        assert versions[1].body == "V2"


@pytest.mark.django_db
class TestHasVersions:
    """Tests for descriptions_repo.has_versions()."""

    def test_no_versions(self, ticket):
        assert descriptions_repo.has_versions(ticket.id) is False

    def test_after_edit(self, ticket, staff_user):
        descriptions_repo.edit_description(ticket.id, "V2", staff_user.id)
        assert descriptions_repo.has_versions(ticket.id) is True
