"""
Integration tests for the repository layer.

These tests hit the database (Supabase DEV via Django ORM).
They verify that repos correctly persist, retrieve, and return Pydantic DTOs.
"""

import uuid

import pytest

from tickets.repos import (
    attachments_repo,
    eventlog_repo,
    organizations_repo,
    participants_repo,
    tickets_repo,
)
from tickets.repos.errors import ConflictError, NotFoundError
from tickets.types.dto import EventEntry, TicketDraft
from tickets.types.repo_dto import (
    AttachmentInfo,
    EventLogDetail,
    OrganizationSummary,
    ParticipantInfo,
    TicketDetail,
)


# ─────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────


@pytest.fixture
def org(db):
    """Create a test organization via the ORM (bootstrap — repos don't have create_org yet)."""
    from tickets.models import Organization

    return Organization.objects.create(
        name="Test Corp",
        slug="test-corp",
        tier="client",
    )


@pytest.fixture
def user(db):
    """Create a test user."""
    from accounts.models import User

    return User.objects.create_user(
        email="testuser@example.com",
        password="testpass123",
    )


@pytest.fixture
def staff_user(db):
    """Create a staff user for actor_id references."""
    from accounts.models import User

    return User.objects.create_user(
        email="staff@example.com",
        password="staffpass123",
        role="staff",
    )


@pytest.fixture
def draft(user, org):
    """A valid TicketDraft for testing."""
    return TicketDraft(
        title="Test ticket title",
        description="This is a test ticket description for integration tests.",
        pathway="issue",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=org.id,
        opened_on_behalf=False,
    )


@pytest.fixture
def ticket_detail(draft, user):
    """Create and return a persisted TicketDetail DTO."""
    return tickets_repo.create_ticket(draft, actor_id=user.id)


# ─────────────────────────────────────────────────────────────────────
# Ticket Repo Tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestTicketsRepo:

    def test_create_ticket_returns_dto(self, draft, user):
        result = tickets_repo.create_ticket(draft, actor_id=user.id)

        assert isinstance(result, TicketDetail)
        assert result.title == "Test ticket title"
        assert result.status == "new"
        assert result.urgency == "medium"
        assert result.pathway == "issue"
        assert result.requester_id == user.id

    def test_create_ticket_has_8_or_9_digit_reference(self, draft, user):
        result = tickets_repo.create_ticket(draft, actor_id=user.id)

        assert 10_000_000 <= result.reference_number <= 999_999_999

    def test_random_reference_numbers_are_unique(self, draft, user):
        r1 = tickets_repo.create_ticket(draft, actor_id=user.id)
        r2 = tickets_repo.create_ticket(draft, actor_id=user.id)

        assert r1.reference_number != r2.reference_number
        assert 10_000_000 <= r1.reference_number <= 999_999_999
        assert 10_000_000 <= r2.reference_number <= 999_999_999

    def test_create_ticket_logs_created_event(self, draft, user):
        result = tickets_repo.create_ticket(draft, actor_id=user.id)

        events = eventlog_repo.list_events(result.id)
        assert len(events) == 1
        assert events[0].action == "created"
        assert events[0].actor_id == user.id

    def test_get_ticket_by_id(self, ticket_detail):
        fetched = tickets_repo.get_ticket(ticket_detail.id)

        assert isinstance(fetched, TicketDetail)
        assert fetched.id == ticket_detail.id
        assert fetched.title == ticket_detail.title

    def test_get_ticket_not_found(self):
        with pytest.raises(NotFoundError):
            tickets_repo.get_ticket(uuid.uuid4())

    def test_get_ticket_by_ref(self, ticket_detail):
        fetched = tickets_repo.get_ticket_by_ref(ticket_detail.reference_number)

        assert fetched.id == ticket_detail.id

    def test_list_tickets_returns_dtos(self, ticket_detail):
        results = tickets_repo.list_tickets()

        assert len(results) >= 1
        assert all(isinstance(t, TicketDetail) for t in results)

    def test_list_tickets_filter_by_status(self, ticket_detail):
        results = tickets_repo.list_tickets(status="new")
        assert any(t.id == ticket_detail.id for t in results)

        results_empty = tickets_repo.list_tickets(status="nonexistent_status")
        assert not any(t.id == ticket_detail.id for t in results_empty)

    def test_update_ticket(self, ticket_detail):
        updated = tickets_repo.update_ticket(
            ticket_detail.id,
            {"title": "Updated title", "urgency": "high"},
        )

        assert isinstance(updated, TicketDetail)
        assert updated.title == "Updated title"
        assert updated.urgency == "high"

    def test_update_ticket_ignores_disallowed_fields(self, ticket_detail):
        updated = tickets_repo.update_ticket(
            ticket_detail.id,
            {"reference_number": 99999},
        )
        assert updated.reference_number == ticket_detail.reference_number

    def test_update_ticket_persists(self, ticket_detail):
        tickets_repo.update_ticket(
            ticket_detail.id,
            {"title": "Persisted title", "urgency": "high"},
        )
        fetched = tickets_repo.get_ticket(ticket_detail.id)

        assert fetched.title == "Persisted title"
        assert fetched.urgency == "high"

    def test_list_tickets_invalid_ordering_falls_back(self, ticket_detail):
        results = tickets_repo.list_tickets(ordering="INVALID; DROP TABLE--")

        assert isinstance(results, list)
        assert any(t.id == ticket_detail.id for t in results)

    def test_update_ticket_not_found(self):
        with pytest.raises(NotFoundError):
            tickets_repo.update_ticket(uuid.uuid4(), {"title": "nope"})


# ─────────────────────────────────────────────────────────────────────
# Organization Repo Tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestOrganizationsRepo:

    def test_get_organization(self, org):
        result = organizations_repo.get_organization(org.id)

        assert isinstance(result, OrganizationSummary)
        assert result.name == "Test Corp"
        assert result.slug == "test-corp"
        assert result.tier == "client"

    def test_get_organization_not_found(self):
        with pytest.raises(NotFoundError):
            organizations_repo.get_organization(uuid.uuid4())

    def test_get_organization_by_slug(self, org):
        result = organizations_repo.get_organization_by_slug("test-corp")
        assert result.id == org.id

    def test_list_organizations(self, org):
        results = organizations_repo.list_organizations()

        assert len(results) >= 1
        assert all(isinstance(o, OrganizationSummary) for o in results)


# ─────────────────────────────────────────────────────────────────────
# Participant Repo Tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestParticipantsRepo:

    def test_add_participant(self, ticket_detail, user):
        result = participants_repo.add_participant(
            ticket_id=ticket_detail.id,
            email="cc@example.com",
            role="cc",
            added_by_id=user.id,
        )

        assert isinstance(result, ParticipantInfo)
        assert result.email == "cc@example.com"
        assert result.role == "cc"
        assert result.ticket_id == ticket_detail.id

    def test_duplicate_participant_raises_conflict(self, ticket_detail, user):
        participants_repo.add_participant(
            ticket_id=ticket_detail.id,
            email="dup@example.com",
        )
        with pytest.raises(ConflictError):
            participants_repo.add_participant(
                ticket_id=ticket_detail.id,
                email="dup@example.com",
            )

    def test_list_participants(self, ticket_detail):
        participants_repo.add_participant(
            ticket_id=ticket_detail.id,
            email="a@example.com",
        )
        participants_repo.add_participant(
            ticket_id=ticket_detail.id,
            email="b@example.com",
        )

        results = participants_repo.list_participants(ticket_detail.id)
        assert len(results) == 2
        assert all(isinstance(p, ParticipantInfo) for p in results)

    def test_remove_participant(self, ticket_detail):
        p = participants_repo.add_participant(
            ticket_id=ticket_detail.id,
            email="remove-me@example.com",
        )
        participants_repo.remove_participant(p.id)

        remaining = participants_repo.list_participants(ticket_detail.id)
        assert not any(r.email == "remove-me@example.com" for r in remaining)

    def test_remove_participant_not_found(self):
        with pytest.raises(NotFoundError):
            participants_repo.remove_participant(uuid.uuid4())


# ─────────────────────────────────────────────────────────────────────
# Attachment Repo Tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestAttachmentsRepo:

    def test_create_attachment(self, ticket_detail, user):
        result = attachments_repo.create_attachment(
            ticket_id=ticket_detail.id,
            uploaded_by_id=user.id,
            filename="report.pdf",
            content_type="application/pdf",
            supabase_key="tickets/abc/report.pdf",
            size_bytes=1024,
        )

        assert isinstance(result, AttachmentInfo)
        assert result.filename == "report.pdf"
        assert result.supabase_key == "tickets/abc/report.pdf"
        assert result.size_bytes == 1024

    def test_list_attachments(self, ticket_detail, user):
        attachments_repo.create_attachment(
            ticket_id=ticket_detail.id,
            uploaded_by_id=user.id,
            filename="a.txt",
            content_type="text/plain",
            supabase_key="key-a",
            size_bytes=10,
        )
        attachments_repo.create_attachment(
            ticket_id=ticket_detail.id,
            uploaded_by_id=user.id,
            filename="b.txt",
            content_type="text/plain",
            supabase_key="key-b",
            size_bytes=20,
        )

        results = attachments_repo.list_attachments(ticket_detail.id)
        assert len(results) == 2
        assert all(isinstance(a, AttachmentInfo) for a in results)

    def test_delete_attachment_returns_key(self, ticket_detail, user):
        att = attachments_repo.create_attachment(
            ticket_id=ticket_detail.id,
            uploaded_by_id=user.id,
            filename="delete-me.pdf",
            content_type="application/pdf",
            supabase_key="key-to-delete",
            size_bytes=100,
        )

        returned_key = attachments_repo.delete_attachment(att.id)
        assert returned_key == "key-to-delete"

        remaining = attachments_repo.list_attachments(ticket_detail.id)
        assert not any(a.filename == "delete-me.pdf" for a in remaining)

    def test_delete_attachment_not_found(self):
        with pytest.raises(NotFoundError):
            attachments_repo.delete_attachment(uuid.uuid4())


# ─────────────────────────────────────────────────────────────────────
# EventLog Repo Tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestEventLogRepo:

    def test_log_event(self, ticket_detail, user):
        event = EventEntry(
            action="classified",
            old_value="|medium",
            new_value="product_bug|high",
            metadata={"classification_method": "manual"},
        )
        result = eventlog_repo.log_event(
            ticket_id=ticket_detail.id,
            event=event,
            actor_id=user.id,
        )

        assert isinstance(result, EventLogDetail)
        assert result.action == "classified"
        assert result.old_value == "|medium"
        assert result.new_value == "product_bug|high"
        assert result.metadata == {"classification_method": "manual"}
        assert result.actor_id == user.id

    def test_list_events_chronological(self, ticket_detail, user):
        for action in ["classified", "transitioned", "assigned"]:
            eventlog_repo.log_event(
                ticket_id=ticket_detail.id,
                event=EventEntry(action=action),
                actor_id=user.id,
            )

        events = eventlog_repo.list_events(ticket_detail.id)
        # First event is the auto-created "created" event from ticket creation
        assert events[0].action == "created"
        assert events[1].action == "classified"
        assert events[2].action == "transitioned"
        assert events[3].action == "assigned"
        assert all(isinstance(e, EventLogDetail) for e in events)
