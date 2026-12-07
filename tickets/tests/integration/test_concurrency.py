"""Integration tests for optimistic locking (concurrency safety)."""

import pytest
from django.urls import reverse
from django.utils import timezone

from tickets.models import Ticket
from tickets.repos.errors import StaleUpdateError


def _create_ticket(user, *, title="Test ticket", org=None):
    """Helper: create a ticket via the repo for test setup."""
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description="Test ticket for concurrency testing.",
        pathway="issue",
        service_line="",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=org.id if org else user.organization_id,
        opened_on_behalf=False,
    )
    return tickets_repo.create_ticket(draft, actor_id=user.id)


@pytest.mark.django_db
class TestOptimisticLocking:
    def test_transition_with_stale_timestamp_shows_error(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        Ticket.objects.filter(pk=ticket.id).update(category="product_bug", subcategory="ui_frontend")
        stale_ts = "2020-01-01T00:00:00+00:00"
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(
            url, {"action": "triage", "ticket_updated_at": stale_ts}, follow=True
        )
        content = response.content.decode()
        assert "modified by another user" in content
        # Status should NOT have changed
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.status == "new"

    def test_transition_with_current_timestamp_succeeds(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        Ticket.objects.filter(pk=ticket.id).update(category="product_bug", subcategory="ui_frontend")
        # Use the actual updated_at from the DB
        db_ticket = Ticket.objects.get(pk=ticket.id)
        current_ts = db_ticket.updated_at.isoformat()
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(
            url, {"action": "triage", "ticket_updated_at": current_ts}
        )
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.status == "triaged"

    def test_assign_with_stale_timestamp_shows_error(self, staff_authenticated_client, user, staff_user):
        ticket = _create_ticket(user)
        from tickets.models import Ticket
        Ticket.objects.filter(pk=ticket.id).update(status="triaged")
        stale_ts = "2020-01-01T00:00:00+00:00"
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(
            url, {"assignee_id": str(staff_user.id), "ticket_updated_at": stale_ts}, follow=True
        )
        content = response.content.decode()
        assert "modified by another user" in content
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.assignee_id is None

    def test_update_without_timestamp_backward_compat(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        Ticket.objects.filter(pk=ticket.id).update(category="product_bug", subcategory="ui_frontend")
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        # No ticket_updated_at field at all -- should still work (backward compat)
        response = staff_authenticated_client.post(url, {"action": "triage"})
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.status == "triaged"

    def test_repo_stale_update_raises_error(self, user):
        from tickets.repos import tickets_repo
        from datetime import datetime, timezone as dt_tz

        ticket = _create_ticket(user)
        stale_time = datetime(2020, 1, 1, tzinfo=dt_tz.utc)

        with pytest.raises(StaleUpdateError):
            tickets_repo.update_ticket(
                ticket.id,
                {"status": "triaged"},
                expected_updated_at=stale_time,
            )
