"""
Pixel-render guard for kanban ticket-label pills.

Background: kanban label-pill markup was extracted from inline form into a
shared partial (templates/partials/_ticket_labels_inline.html) so the staff
queue could reuse it. Pre-existing kanban tests assert the `labels_map`
context variable is populated, but they do NOT assert the rendered HTML
pills — meaning a refactor regression in pill markup or whitespace would
slip through. This file pins:

1. Label NAMES render in the kanban response.
2. Pill colour triplet (`{hex}20` bg / full hex / `{hex}40` border) renders.
3. NO whitespace between consecutive `</span><span` pill boundaries — the
   single-line partial form must not introduce text nodes that browsers
   would render as visible inter-pill gaps.
"""

import re

import pytest

from tickets.models import Ticket
from tickets.repos import labels_repo


def _create_ticket(*, ref: int, org, requester, title: str = "Kanban label test") -> Ticket:
    return Ticket.objects.create(
        reference_number=ref,
        title=title,
        description="seed",
        pathway="issue",
        status="new",
        urgency="medium",
        requester=requester,
        organization=org,
    )


@pytest.mark.django_db
class TestKanbanLabelRender:
    """The kanban card must render label pills with stable HTML."""

    def test_label_names_render_in_kanban_response(
        self, staff_authenticated_client, org, user, staff_user
    ):
        """Two labels attached → both names appear in the kanban HTML."""
        ticket = _create_ticket(ref=99970001, org=org, requester=user)
        a = labels_repo.create_label(name="Tech-Render-A", colour="#22c55e", organization_id=org.id)
        b = labels_repo.create_label(name="Tech-Render-B", colour="#0ea5e9", organization_id=org.id)
        labels_repo.assign_label(ticket_id=ticket.id, label_id=a.id, assigned_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=ticket.id, label_id=b.id, assigned_by_id=staff_user.id)

        resp = staff_authenticated_client.get("/tickets/board/")
        assert resp.status_code == 200
        html = resp.content.decode()

        assert "Tech-Render-A" in html
        assert "Tech-Render-B" in html

    def test_pill_colour_triplet_renders(
        self, staff_authenticated_client, org, user, staff_user
    ):
        """Pill must use {hex}20 bg / {hex} text / {hex}40 border, matching
        the historic kanban inline markup byte-for-byte."""
        ticket = _create_ticket(ref=99970002, org=org, requester=user)
        lbl = labels_repo.create_label(
            name="ColourCheck", colour="#a855f7", organization_id=org.id
        )
        labels_repo.assign_label(ticket_id=ticket.id, label_id=lbl.id, assigned_by_id=staff_user.id)

        resp = staff_authenticated_client.get("/tickets/board/")
        html = resp.content.decode()

        assert "background-color: #a855f720" in html
        assert "color: #a855f7" in html
        assert "border-color: #a855f740" in html

    def test_no_whitespace_between_consecutive_pills(
        self, staff_authenticated_client, org, user, staff_user
    ):
        """Regression guard for the partial-extract refactor: the loop body
        must produce `</span><span ...>` with NO whitespace, otherwise
        browsers render visible gaps between adjacent inline-flex pills.

        The partial is single-line for exactly this reason — but the test
        pins the contract so a future re-indent doesn't silently break it.
        """
        ticket = _create_ticket(ref=99970003, org=org, requester=user)
        for i, hex_colour in enumerate(["#ef4444", "#f59e0b", "#10b981"]):
            lbl = labels_repo.create_label(
                name=f"AdjacentPill-{i}", colour=hex_colour, organization_id=org.id
            )
            labels_repo.assign_label(ticket_id=ticket.id, label_id=lbl.id, assigned_by_id=staff_user.id)

        resp = staff_authenticated_client.get("/tickets/board/")
        html = resp.content.decode()

        # Find the kanban card's labels container and assert the inter-pill
        # boundary has zero whitespace. We scope to the first occurrence
        # of an `AdjacentPill-` label name and look at the markup around it.
        first_pill_idx = html.find("AdjacentPill-0")
        assert first_pill_idx != -1
        # The loop emits: `</span><span ...>AdjacentPill-1</span>...`
        # Scan a window forward and confirm no `</span> <span` (with space).
        window = html[first_pill_idx : first_pill_idx + 1000]
        assert not re.search(r"</span>\s+<span\s+class=\"inline-flex", window), (
            "Whitespace between consecutive pills detected — partial refactor "
            "introduced inter-tag whitespace that browsers will render as visible gaps."
        )
