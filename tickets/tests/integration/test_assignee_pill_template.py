"""Assignee pill template render tests.

Verifies the "Alice +2" pattern via server-rendered HTML on the staff queue.
"""

from __future__ import annotations

import pytest
from django.urls import reverse

from tickets.models import Ticket as TicketModel
from tickets.repos import assignees_repo, tickets_repo
from tickets.types.dto import TicketDraft


def _make_ticket(user, *, status="triaged"):
    draft = TicketDraft(
        title="Pill render test",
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
    return ticket


@pytest.mark.django_db
class TestAssigneePillTemplate:
    def test_renders_unassigned_when_zero_assignees(self, staff_authenticated_client, user):
        _make_ticket(user)
        resp = staff_authenticated_client.get(reverse("staff_ticket_queue"))
        assert resp.status_code == 200
        body = resp.content.decode("utf-8")
        # The pill renders "Unassigned" italic when ticket has no assignees.
        assert "Unassigned" in body

    def test_renders_single_name_when_one_assignee(
        self, staff_authenticated_client, user, staff_user
    ):
        ticket = _make_ticket(user)
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=staff_user.id)
        resp = staff_authenticated_client.get(reverse("staff_ticket_queue"))
        body = resp.content.decode("utf-8")
        # The pill shows the staff_user's full name; no +N suffix.
        assert staff_user.full_name in body
        # data-assignee-pill attribute is present on the pill wrapper
        assert "data-assignee-pill" in body
        # +N is NOT shown when count == 1 (no `+0` text)
        assert ">+0<" not in body

    def test_renders_alice_plus_two_when_three_assignees(
        self, staff_authenticated_client, user, staff_user, second_staff_user, admin_user
    ):
        ticket = _make_ticket(user)
        for u in (staff_user, second_staff_user, admin_user):
            assignees_repo.add_assignee(ticket_id=ticket.id, user_id=u.id)
        resp = staff_authenticated_client.get(reverse("staff_ticket_queue"))
        body = resp.content.decode("utf-8")
        # Cache = admin_user (most recent); pill displays admin's name + "+2"
        assert admin_user.full_name in body
        assert "+2" in body

    def test_pill_partial_docstring_does_not_leak_into_rendered_html(
        self, staff_authenticated_client, user, staff_user
    ):
        """Regression for production hotfix 2026-05-01: the partial used `{# ... #}`
        for its multi-line docstring, which Django treats as single-line only.
        Result: docstring leaked into every assignee column cell as plain text.
        """
        ticket = _make_ticket(user)
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=staff_user.id)
        resp = staff_authenticated_client.get(reverse("staff_ticket_queue"))
        body = resp.content.decode("utf-8")
        # None of the docstring's signal phrases should appear in the rendered output.
        assert "Multi-assignee" not in body  # from pill docstring
        assert "show_unassigned" not in body  # from pill docstring args
        assert "TicketDetail (must include" not in body
