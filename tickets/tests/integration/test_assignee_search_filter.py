"""M2M-aware filter + search tests."""

from __future__ import annotations

import pytest
from django.urls import reverse

from tickets.models import Ticket as TicketModel
from tickets.repos import assignees_repo, tickets_repo
from tickets.types.dto import TicketDraft


def _make_ticket(user, *, title="Phase 8 test", status="triaged", category="product_bug"):
    draft = TicketDraft(
        title=title,
        description="x" * 50,
        pathway="issue",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=user.organization_id,
    )
    ticket = tickets_repo.create_ticket(draft, actor_id=user.id)
    if status != "new":
        TicketModel.objects.filter(pk=ticket.id).update(status=status, category=category)
    return ticket


@pytest.mark.django_db
class TestKanbanAssigneeFilter:
    def test_kanban_filter_returns_tickets_where_user_is_any_assignee(
        self, staff_authenticated_client, user, staff_user, second_staff_user
    ):
        """Ticket with [staff_user, second_staff_user]; cache=second_staff_user; filter on staff_user → still matches."""
        ticket = _make_ticket(user)
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=staff_user.id)
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=second_staff_user.id)
        # Cache is now second_staff_user (most recently added)
        assert TicketModel.objects.get(pk=ticket.id).assignee_id == second_staff_user.id

        # Filter on staff_user (NOT the cache) — should still find this ticket via M2M
        response = staff_authenticated_client.get(
            reverse("kanban_board") + f"?assignee={staff_user.id}"
        )
        board = response.context["board_data"]
        assert board.total_tickets == 1


@pytest.mark.django_db
class TestSearchAssigneeMatch:
    def test_search_finds_ticket_where_user_is_assignee(
        self, staff_authenticated_client, user, staff_user
    ):
        """Search by assignee's first_name finds the ticket."""
        ticket = _make_ticket(user)
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=staff_user.id)
        # staff_user.first_name is "Tech" per conftest
        results = tickets_repo.list_tickets(search=staff_user.first_name, limit=10)
        ticket_ids = [t.id for t in results]
        assert ticket.id in ticket_ids

    def test_search_results_are_unique(
        self, staff_authenticated_client, user, staff_user, second_staff_user
    ):
        """Search matching multiple assignees on same ticket returns ONE row (no JOIN duplicates)."""
        ticket = _make_ticket(user)
        # Both staff users have first_name with "T" prefix? second_staff_user is "Senior" per conftest.
        # Use a search that matches BOTH the requester (user) AND an assignee — should still dedupe.
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=staff_user.id)
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=second_staff_user.id)
        results = tickets_repo.list_tickets(search=staff_user.first_name, limit=10)
        # Filter to just this ticket — assert it appears at most once
        matching = [t for t in results if t.id == ticket.id]
        assert len(matching) == 1


@pytest.mark.django_db
class TestWithAssigneesDataFlow:
    def test_list_tickets_with_assignees_data_flow(
        self, user, staff_user, second_staff_user
    ):
        """list_tickets(with_assignees=True) populates DTO.assignees for templates."""
        ticket = _make_ticket(user)
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=staff_user.id)
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=second_staff_user.id)

        results = tickets_repo.list_tickets(with_assignees=True, limit=10)
        matching = [t for t in results if t.id == ticket.id]
        assert len(matching) == 1
        dto = matching[0]
        assert len(dto.assignees) == 2
        user_ids = {a.user_id for a in dto.assignees}
        assert user_ids == {staff_user.id, second_staff_user.id}
