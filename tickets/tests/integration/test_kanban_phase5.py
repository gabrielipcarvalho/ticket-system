"""Integration tests for Phase 5 — Swimlanes & WIP Limits — 5 tests."""

import pytest
from django.urls import reverse

from tickets.models import Ticket


def _create_ticket(user, *, org=None, status="new", service_line=""):
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title="Phase 5 test ticket",
        description="Test description for Phase 5.",
        pathway="issue", service_line=service_line, status=status,
        urgency="medium", requester_id=user.id,
        organization_id=org.id if org else user.organization_id,
        opened_on_behalf=False,
    )
    ticket = tickets_repo.create_ticket(draft, actor_id=user.id)
    if status != "new":
        Ticket.objects.filter(id=ticket.id).update(
            status=status, category="software", subcategory="bug",
        )
    return ticket


@pytest.mark.django_db
class TestNewSwimlaneParams:
    def test_service_line_swimlane(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org, service_line="it_general")
        response = staff_authenticated_client.get(reverse("kanban_board") + "?swimlane=service_line")
        assert response.status_code == 200
        assert response.context["swimlane_mode"] == "service_line"

    def test_sla_swimlane(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board") + "?swimlane=sla")
        assert response.status_code == 200
        assert response.context["swimlane_mode"] == "sla"


@pytest.mark.django_db
class TestWipDisplay:
    def test_wip_indicator_in_context(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        board = response.context["board_data"]
        # Board should have column headers with wip_limit fields
        for col in board.column_headers:
            assert hasattr(col, "wip_limit")
            assert hasattr(col, "wip_exceeded")

    def test_wip_exceeded_renders(self, staff_authenticated_client, org, staff_user):
        # Create enough in_progress tickets to exceed default WIP (15)
        for i in range(16):
            _create_ticket(staff_user, org=org, status="in_progress")
        response = staff_authenticated_client.get(reverse("kanban_board"))
        board = response.context["board_data"]
        ip_col = next((h for h in board.column_headers if h.key == "in_progress"), None)
        assert ip_col is not None
        assert ip_col.wip_exceeded

    def test_swimlane_options_include_new(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        content = response.content.decode()
        assert "service_line" in content
        assert "sla" in content
