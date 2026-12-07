"""Multi-assignee end-to-end coverage.

Tests covering the full multi-assignee lifecycle: cap, cache invariant, notification
fan-out, kanban swimlane membership, and self-add/remove.
"""

from __future__ import annotations

import pytest
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.constants.roles import Role
from accounts.models import User
from tickets.constants.assignment import MAX_ASSIGNEES_PER_TICKET
from tickets.models import Ticket as TicketModel
from tickets.models import TicketAssignee
from tickets.notification_dispatch import send_notification
from tickets.repos import assignees_repo, tickets_repo
from tickets.types.dto import TicketDraft


_EMAIL_SETTINGS = override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST_PASSWORD="test-key",
    SITE_URL="https://support.example.com",
    STAFF_NOTIFICATION_EMAIL="tickets@example.com",
)


def _make_ticket(user, *, status="triaged"):
    draft = TicketDraft(
        title="Phase 9 e2e",
        description="x" * 50,
        pathway="issue",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=user.organization_id,
    )
    ticket = tickets_repo.create_ticket(draft, actor_id=user.id)
    if status != "new":
        TicketModel.objects.filter(pk=ticket.id).update(status=status, category="product_bug")
    return TicketModel.objects.get(pk=ticket.id)


def _make_staff_user(org, suffix):
    return User.objects.create_user(
        email=f"phase9_{suffix}@example.com",
        password="x",
        first_name=f"Phase9-{suffix}",
        last_name="User",
        role=Role.STAFF.value,
        organization=org,
        is_active=True,
    )


@pytest.mark.django_db
class TestMultiAssigneeE2E:
    def test_create_assign_cache_flips_to_most_recent(self, user, staff_user, second_staff_user):
        """Add user A then user B → cache flips to B (most-recently-added invariant)."""
        ticket = _make_ticket(user)
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=staff_user.id)
        assert TicketModel.objects.get(pk=ticket.id).assignee_id == staff_user.id
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=second_staff_user.id)
        assert TicketModel.objects.get(pk=ticket.id).assignee_id == second_staff_user.id

    def test_cap_enforcement_returns_409(
        self, staff_authenticated_client, user, staff_user, second_staff_user, admin_user, org_admin_user, org
    ):
        """Add 5 assignees; 6th add via view returns 409 Conflict."""
        ticket = _make_ticket(user)
        seeds = [staff_user, second_staff_user, admin_user, org_admin_user, _make_staff_user(org, "5")]
        assert len(seeds) == MAX_ASSIGNEES_PER_TICKET
        for u in seeds:
            assignees_repo.add_assignee(ticket_id=ticket.id, user_id=u.id)
        u6 = _make_staff_user(org, "6")
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        resp = staff_authenticated_client.post(
            url,
            {"action": "add", "user_id": str(u6.id)},
            HTTP_HX_REQUEST="true",
        )
        assert resp.status_code == 409

    def test_remove_most_recent_rolls_back_cache(self, user, staff_user, second_staff_user, admin_user):
        """Add 3; remove most-recent; cache rolls back to second-most-recent."""
        ticket = _make_ticket(user)
        for u in (staff_user, second_staff_user, admin_user):
            assignees_repo.add_assignee(ticket_id=ticket.id, user_id=u.id)
        # Cache = admin_user (most recent)
        assert TicketModel.objects.get(pk=ticket.id).assignee_id == admin_user.id
        assignees_repo.remove_assignee(ticket_id=ticket.id, user_id=admin_user.id)
        # Cache rolls back to second_staff_user (next-most-recent remaining)
        assert TicketModel.objects.get(pk=ticket.id).assignee_id == second_staff_user.id

    def test_remove_last_sets_cache_none(self, user, staff_user):
        ticket = _make_ticket(user)
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=staff_user.id)
        assignees_repo.remove_assignee(ticket_id=ticket.id, user_id=staff_user.id)
        assert TicketModel.objects.get(pk=ticket.id).assignee_id is None

    @_EMAIL_SETTINGS
    def test_status_changed_fans_out_to_all_assignees(
        self, user, staff_user, second_staff_user, admin_user, org
    ):
        """Status_changed notification reaches all 3 assignees + requester + staff inbox."""
        ticket = _make_ticket(user)
        for u in (staff_user, second_staff_user, admin_user):
            assignees_repo.add_assignee(ticket_id=ticket.id, user_id=u.id)
        ticket_dto = tickets_repo.get_ticket(ticket.id)
        send_notification(
            event_type="status_changed",
            ticket=ticket_dto,
            old_status="triaged",
            new_status="in_progress",
        )
        to_addrs = set()
        for msg in mail.outbox:
            to_addrs.update(msg.to)
        assert staff_user.email in to_addrs
        assert second_staff_user.email in to_addrs
        assert admin_user.email in to_addrs
        assert user.email in to_addrs
        assert "tickets@example.com" in to_addrs

    def test_kanban_swimlane_appears_in_each_assignee_row(
        self, staff_authenticated_client, user, staff_user, second_staff_user, admin_user
    ):
        """Ticket with 3 assignees rendered with swimlane=assignee → ticket appears in 3 swimlane buckets."""
        ticket = _make_ticket(user)
        for u in (staff_user, second_staff_user, admin_user):
            assignees_repo.add_assignee(ticket_id=ticket.id, user_id=u.id)
        resp = staff_authenticated_client.get(
            reverse("kanban_board") + "?swimlane=assignee"
        )
        board = resp.context["board_data"]
        # Count how many swimlanes have this ticket id in any of their columns
        ticket_id_str = str(ticket.id)
        appearances = sum(
            1 for sw in board.swimlanes
            for col in sw.columns
            if ticket_id_str in col.ticket_ids
        )
        assert appearances == 3

    def test_self_add_and_self_remove(self, staff_authenticated_client, user, staff_user):
        """Any operator staff can add/remove themselves freely."""
        ticket = _make_ticket(user)
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        # staff_user adds themselves
        resp = staff_authenticated_client.post(
            url, {"action": "add", "user_id": str(staff_user.id)}
        )
        assert resp.status_code == 302
        assert assignees_repo.count_assignees(ticket.id) == 1
        # staff_user removes themselves
        resp = staff_authenticated_client.post(
            url, {"action": "remove", "user_id": str(staff_user.id)}
        )
        assert resp.status_code == 302
        assert assignees_repo.count_assignees(ticket.id) == 0
