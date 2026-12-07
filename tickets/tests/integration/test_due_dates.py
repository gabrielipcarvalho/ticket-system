"""Integration tests for Due Dates & Card Aging (Phase 3) — 13 tests."""

import pytest
from django.urls import reverse

from tickets.models import Ticket


def _create_ticket(user, *, title="Due date test", org=None, status="new"):
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description="Test description for due date tests.",
        pathway="issue",
        service_line="",
        status=status,
        urgency="medium",
        requester_id=user.id,
        organization_id=org.id if org else user.organization_id,
        opened_on_behalf=False,
    )
    ticket = tickets_repo.create_ticket(draft, actor_id=user.id)
    if status != "new":
        updates = {"status": status, "category": "software", "subcategory": "bug"}
        Ticket.objects.filter(id=ticket.id).update(**updates)
    return ticket


@pytest.mark.django_db
class TestSetDueDateView:
    def test_requires_login(self, client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        response = client.post(reverse("ticket_set_due_date", args=[t.reference_number]))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_staff_only(self, authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        response = authenticated_client.post(reverse("ticket_set_due_date", args=[t.reference_number]))
        assert response.status_code == 403

    def test_set_due_date(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.post(
            reverse("ticket_set_due_date", args=[t.reference_number]),
            {"due_date": "2026-04-15"},
        )
        assert response.status_code == 302
        t_obj = Ticket.objects.get(id=t.id)
        assert t_obj.due_date is not None
        assert t_obj.due_date.day == 15
        assert t_obj.due_date.month == 4

    def test_clear_due_date(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        # Set first
        staff_authenticated_client.post(
            reverse("ticket_set_due_date", args=[t.reference_number]),
            {"due_date": "2026-04-15"},
        )
        # Clear
        response = staff_authenticated_client.post(
            reverse("ticket_set_due_date", args=[t.reference_number]),
            {"due_date": ""},
        )
        assert response.status_code == 302
        t_obj = Ticket.objects.get(id=t.id)
        assert t_obj.due_date is None

    def test_invalid_date(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.post(
            reverse("ticket_set_due_date", args=[t.reference_number]),
            {"due_date": "not-a-date"},
        )
        assert response.status_code == 302
        t_obj = Ticket.objects.get(id=t.id)
        assert t_obj.due_date is None

    def test_next_redirect(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        board_url = reverse("kanban_board")
        response = staff_authenticated_client.post(
            reverse("ticket_set_due_date", args=[t.reference_number]),
            {"due_date": "2026-04-15", "next": board_url},
        )
        assert response.status_code == 302
        assert response.url == board_url

    def test_next_redirect_rejects_absolute(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.post(
            reverse("ticket_set_due_date", args=[t.reference_number]),
            {"due_date": "2026-04-15", "next": "https://evil.example.com"},
        )
        assert response.status_code == 302
        assert "evil.example.com" not in response.url

    def test_not_found(self, staff_authenticated_client):
        response = staff_authenticated_client.post(
            reverse("ticket_set_due_date", args=[99999999]),
            {"due_date": "2026-04-15"},
        )
        assert response.status_code == 404


@pytest.mark.django_db
class TestBoardDueDateIntegration:
    def test_board_has_due_date_map(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        assert "due_date_map" in response.context

    def test_board_has_staleness_map(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        assert "staleness_map" in response.context

    def test_board_sort_by_due_date(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board") + "?sort=due_date")
        assert response.status_code == 200
        assert response.context["sort_key"] == "due_date"

    def test_due_date_in_dto(self, staff_user, org):
        from tickets.repos import tickets_repo
        t = _create_ticket(staff_user, org=org)
        Ticket.objects.filter(id=t.id).update(due_date="2026-05-01T23:59:59Z")
        ticket = tickets_repo.get_ticket_by_ref(t.reference_number)
        assert ticket.due_date is not None

    def test_eventlog_on_set(self, staff_authenticated_client, staff_user, org):
        from tickets.models import EventLog
        t = _create_ticket(staff_user, org=org)
        staff_authenticated_client.post(
            reverse("ticket_set_due_date", args=[t.reference_number]),
            {"due_date": "2026-04-15"},
        )
        events = EventLog.objects.filter(ticket_id=t.id, action="due_date_set")
        assert events.count() == 1
