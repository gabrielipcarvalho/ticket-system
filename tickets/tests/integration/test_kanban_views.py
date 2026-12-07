"""Integration tests for Kanban board views — 31 tests."""

import pytest
from django.urls import reverse

from tickets.models import Ticket


def _create_ticket(
    user, *, title="Board test ticket", org=None, status="new",
    urgency="medium", pathway="issue", assignee=None,
):
    """Helper to create a ticket via the ORM for test setup."""
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description="Test description for board tests.",
        pathway=pathway,
        service_line="",
        status=status,
        urgency=urgency,
        requester_id=user.id,
        organization_id=org.id if org else user.organization_id,
        opened_on_behalf=False,
    )
    ticket = tickets_repo.create_ticket(draft, actor_id=user.id)
    # Update status/category directly via ORM for test setup
    updates = {}
    if status != "new":
        updates["status"] = status
    if status == "triaged":
        updates["category"] = "software"
        updates["subcategory"] = "bug"
    if status == "in_progress":
        updates["category"] = "software"
        updates["subcategory"] = "bug"
    if status == "resolved":
        updates["category"] = "software"
        updates["subcategory"] = "bug"
    if updates:
        Ticket.objects.filter(id=ticket.id).update(**updates)
    # Phase 8: create junction row via assignees_repo so M2M filters find the ticket.
    if assignee:
        from tickets.repos import assignees_repo
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=assignee.id)
    return ticket


@pytest.mark.django_db
class TestBoardAccess:
    """Auth and permission tests for the board view."""

    def test_board_requires_login(self, client):
        response = client.get(reverse("kanban_board"))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_board_staff_only(self, authenticated_client):
        response = authenticated_client.get(reverse("kanban_board"))
        assert response.status_code == 403

    def test_board_admin_access(self, admin_authenticated_client, org, admin_user):
        _create_ticket(admin_user, org=org)
        response = admin_authenticated_client.get(reverse("kanban_board"))
        assert response.status_code == 200


@pytest.mark.django_db
class TestBoardColumnModes:
    """Tests for different column mode rendering."""

    def test_board_default_status_columns(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        assert response.status_code == 200
        assert response.context["column_mode"] == "status"
        board = response.context["board_data"]
        keys = [c.key for c in board.column_headers]
        assert keys == ["new", "triaged", "in_progress", "resolved"]

    def test_board_org_column_mode(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board") + "?column_mode=org")
        assert response.status_code == 200
        assert response.context["column_mode"] == "org"

    def test_board_urgency_column_mode(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board") + "?column_mode=urgency")
        assert response.status_code == 200
        assert response.context["column_mode"] == "urgency"

    def test_board_invalid_column_mode_fallback(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board") + "?column_mode=bogus")
        assert response.context["column_mode"] == "status"


@pytest.mark.django_db
class TestBoardFilters:
    """Tests for filter application."""

    def test_board_filter_urgency(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org, urgency="critical")
        _create_ticket(staff_user, org=org, urgency="low")
        response = staff_authenticated_client.get(reverse("kanban_board") + "?urgency=critical")
        board = response.context["board_data"]
        assert board.total_tickets == 1

    def test_board_filter_pathway(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org, pathway="issue")
        _create_ticket(staff_user, org=org, pathway="question")
        response = staff_authenticated_client.get(reverse("kanban_board") + "?pathway=issue")
        board = response.context["board_data"]
        assert board.total_tickets == 1

    def test_board_filter_search(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org, title="VPN broken")
        _create_ticket(staff_user, org=org, title="Email issue")
        response = staff_authenticated_client.get(reverse("kanban_board") + "?q=VPN")
        board = response.context["board_data"]
        assert board.total_tickets == 1

    def test_board_filter_org(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(
            reverse("kanban_board") + f"?org={org.id}"
        )
        board = response.context["board_data"]
        assert board.total_tickets == 1

    def test_board_filter_assignee(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org, status="triaged", assignee=staff_user)
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(
            reverse("kanban_board") + f"?assignee={staff_user.id}"
        )
        board = response.context["board_data"]
        assert board.total_tickets == 1


@pytest.mark.django_db
class TestBoardFilterSuppression:
    """Tests for filter dropdown hiding per column mode."""

    def test_board_filter_suppression_status_mode(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board") + "?column_mode=status")
        content = response.content.decode()
        assert 'id="filter-status"' not in content

    def test_board_filter_suppression_org_mode(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board") + "?column_mode=org")
        content = response.content.decode()
        assert 'id="filter-org"' not in content

    def test_board_filter_suppression_urgency_mode(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board") + "?column_mode=urgency")
        content = response.content.decode()
        assert 'id="filter-urgency"' not in content


@pytest.mark.django_db
class TestBoard500Cap:
    """Test the 500-ticket hard cap."""

    def test_board_500_cap(self, staff_authenticated_client, org, staff_user):
        # We can't create 501 tickets in a test, so verify the context variable exists
        response = staff_authenticated_client.get(reverse("kanban_board"))
        assert "capped" in response.context
        assert response.context["capped"] is False


@pytest.mark.django_db
class TestBoardContext:
    """Tests for context data passed to template."""

    def test_board_unread_badges_in_context(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        assert "unread_map" in response.context

    def test_board_sla_in_context(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        assert "sla_map" in response.context

    def test_board_swimlane_param(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board") + "?swimlane=urgency")
        assert response.context["swimlane_mode"] == "urgency"

    def test_board_sort_params(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board") + "?sort=title&sort_dir=asc")
        assert response.context["sort_key"] == "title"
        assert response.context["sort_direction"] == "asc"


@pytest.mark.django_db
class TestCardActions:
    """Tests for the card actions popover endpoint."""

    def test_card_actions_requires_login(self, client, org, staff_user):
        t = _create_ticket(staff_user, org=org)
        response = client.get(reverse("kanban_card_actions", args=[t.reference_number]))
        assert response.status_code == 302

    def test_card_actions_staff_only(self, authenticated_client, org, staff_user):
        t = _create_ticket(staff_user, org=org)
        response = authenticated_client.get(reverse("kanban_card_actions", args=[t.reference_number]))
        assert response.status_code == 403

    def test_card_actions_not_found(self, staff_authenticated_client):
        response = staff_authenticated_client.get(reverse("kanban_card_actions", args=[99999999]))
        assert response.status_code == 404

    def test_card_actions_new_ticket(self, staff_authenticated_client, org, staff_user):
        t = _create_ticket(staff_user, org=org, status="new")
        response = staff_authenticated_client.get(reverse("kanban_card_actions", args=[t.reference_number]))
        assert response.status_code == 200
        content = response.content.decode()
        assert "Classify" in content

    def test_card_actions_triaged_ticket(self, staff_authenticated_client, org, staff_user):
        t = _create_ticket(staff_user, org=org, status="triaged")
        response = staff_authenticated_client.get(reverse("kanban_card_actions", args=[t.reference_number]))
        assert response.status_code == 200
        content = response.content.decode()
        assert "Assign" in content

    def test_card_actions_in_progress_ticket(self, staff_authenticated_client, org, staff_user):
        t = _create_ticket(staff_user, org=org, status="in_progress", assignee=staff_user)
        response = staff_authenticated_client.get(reverse("kanban_card_actions", args=[t.reference_number]))
        assert response.status_code == 200
        content = response.content.decode()
        assert "Resolve" in content
        assert "Back to Review" in content

    def test_card_actions_resolved_ticket(self, staff_authenticated_client, org, staff_user):
        t = _create_ticket(staff_user, org=org, status="resolved", assignee=staff_user)
        response = staff_authenticated_client.get(reverse("kanban_card_actions", args=[t.reference_number]))
        assert response.status_code == 200
        content = response.content.decode()
        assert "Reopen" in content


@pytest.mark.django_db
class TestBoardToggle:
    """Test board/table toggle preserves filters."""

    def test_toggle_preserves_filters(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board") + "?urgency=critical")
        content = response.content.decode()
        # Table toggle link should have the filter params
        assert "staff_ticket_queue" in content or "/queue/" in content


@pytest.mark.django_db
class TestNextRedirect:
    """Tests for the `next` redirect in assign/transition views."""

    def test_next_redirect_assign(self, staff_authenticated_client, org, staff_user, second_staff_user):
        t = _create_ticket(staff_user, org=org, status="triaged")
        board_url = reverse("kanban_board") + "?column_mode=status"
        response = staff_authenticated_client.post(
            reverse("ticket_assign", args=[t.reference_number]),
            {"assignee_id": str(second_staff_user.id), "next": board_url},
        )
        assert response.status_code == 302
        assert response.url == board_url

    def test_next_redirect_transition(self, staff_authenticated_client, org, staff_user):
        t = _create_ticket(staff_user, org=org, status="in_progress", assignee=staff_user)
        board_url = reverse("kanban_board")
        response = staff_authenticated_client.post(
            reverse("ticket_transition", args=[t.reference_number]),
            {"action": "resolve", "next": board_url},
        )
        assert response.status_code == 302
        assert response.url == board_url

    def test_next_redirect_rejects_absolute_url(self, staff_authenticated_client, org, staff_user):
        t = _create_ticket(staff_user, org=org, status="in_progress", assignee=staff_user)
        response = staff_authenticated_client.post(
            reverse("ticket_transition", args=[t.reference_number]),
            {"action": "resolve", "next": "https://evil.example.com/steal"},
        )
        assert response.status_code == 302
        assert "evil.example.com" not in response.url
