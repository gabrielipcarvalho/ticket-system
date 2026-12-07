"""Multi-assignee assign view tests.

Covers the new action=add/remove/replace dispatch + cap=409 + auto-transition + legacy POST shape.
"""

from __future__ import annotations

import pytest
from django.urls import reverse

from accounts.constants.roles import Role
from accounts.models import User
from tickets.constants.assignment import MAX_ASSIGNEES_PER_TICKET
from tickets.models import Ticket as TicketModel
from tickets.repos import assignees_repo, tickets_repo
from tickets.types.dto import TicketDraft


def _make_ticket(user, *, status="triaged", category="product_bug"):
    draft = TicketDraft(
        title="Assign view test",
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
    return TicketModel.objects.get(pk=ticket.id)


@pytest.mark.django_db
class TestAssignViewActions:
    def test_add_action_succeeds_and_creates_junction_row(
        self, staff_authenticated_client, user, staff_user
    ):
        ticket = _make_ticket(user)
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        resp = staff_authenticated_client.post(
            url, {"action": "add", "user_id": str(staff_user.id)}
        )
        assert resp.status_code == 302
        assert assignees_repo.count_assignees(ticket.id) == 1
        rows = assignees_repo.list_assignees(ticket.id)
        assert rows[0].user_id == staff_user.id

    def test_remove_action_succeeds(self, staff_authenticated_client, user, staff_user):
        ticket = _make_ticket(user, status="in_progress")
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=staff_user.id)
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        resp = staff_authenticated_client.post(
            url, {"action": "remove", "user_id": str(staff_user.id)}
        )
        assert resp.status_code == 302
        assert assignees_repo.count_assignees(ticket.id) == 0

    def test_cap_exceeded_returns_409_for_htmx(
        self, staff_authenticated_client, user, staff_user, second_staff_user, admin_user, org_admin_user
    ):
        ticket = _make_ticket(user)
        # Pre-fill cap (5) using a mix of fixtures + dynamically-created staff users.
        seeds = [staff_user, second_staff_user, admin_user, org_admin_user]
        u5 = User.objects.create_user(
            email="cap5@example.com", password="x",
            first_name="Cap", last_name="Five", role=Role.STAFF.value,
            organization=user.organization, is_active=True,
        )
        seeds.append(u5)
        assert len(seeds) == MAX_ASSIGNEES_PER_TICKET
        for u in seeds:
            assignees_repo.add_assignee(ticket_id=ticket.id, user_id=u.id)
        u6 = User.objects.create_user(
            email="cap6@example.com", password="x",
            first_name="Cap", last_name="Six", role=Role.STAFF.value,
            organization=user.organization, is_active=True,
        )
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        resp = staff_authenticated_client.post(
            url,
            {"action": "add", "user_id": str(u6.id)},
            HTTP_HX_REQUEST="true",
        )
        assert resp.status_code == 409
        assert b"Maximum" in resp.content

    def test_replace_action_removes_all_then_adds(
        self, staff_authenticated_client, user, staff_user, second_staff_user
    ):
        ticket = _make_ticket(user, status="in_progress")
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=staff_user.id)
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        resp = staff_authenticated_client.post(
            url, {"action": "replace", "user_id": str(second_staff_user.id)}
        )
        assert resp.status_code == 302
        rows = assignees_repo.list_assignees(ticket.id)
        assert len(rows) == 1
        assert rows[0].user_id == second_staff_user.id

    def test_legacy_post_shape_with_assignee_id_treats_as_replace(
        self, staff_authenticated_client, user, staff_user
    ):
        """Legacy detail-form / kanban-card-actions POST: `assignee_id=<uuid>` with no action."""
        ticket = _make_ticket(user)
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        resp = staff_authenticated_client.post(
            url, {"assignee_id": str(staff_user.id)}
        )
        assert resp.status_code == 302
        assert assignees_repo.count_assignees(ticket.id) == 1
        assert assignees_repo.list_assignees(ticket.id)[0].user_id == staff_user.id

    def test_auto_transition_triaged_to_in_progress_on_first_assign(
        self, staff_authenticated_client, user, staff_user
    ):
        ticket = _make_ticket(user, status="triaged")
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        resp = staff_authenticated_client.post(
            url, {"action": "add", "user_id": str(staff_user.id)}
        )
        assert resp.status_code == 302
        updated = TicketModel.objects.get(pk=ticket.id)
        assert updated.status == "in_progress"
