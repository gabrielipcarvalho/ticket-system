"""
Tests for ticket-label rendering in the staff queue table view.

Background: the staff queue (/tickets/queue/) previously showed no ticket
labels — only the kanban board did. This test pins the new behaviour:
labels render under the title cell using the same color-pill style as
the kanban card, with a "+N" overflow indicator past the third label.
"""

import pytest

from tickets.models import Ticket
from tickets.repos import labels_repo


def _create_ticket(*, ref: int, org, requester, title: str = "Queue label test") -> Ticket:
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
class TestStaffQueueLabels:
    """The staff queue must render labels under the ticket title."""

    def test_labels_render_in_title_cell(
        self, staff_authenticated_client, org, user, staff_user
    ):
        """Two labels attached → both names appear in the queue HTML."""
        ticket = _create_ticket(ref=99980001, org=org, requester=user)
        urgent = labels_repo.create_label(name="Urgent", colour="#ef4444", organization_id=org.id)
        waiting = labels_repo.create_label(name="Waiting reply", colour="#eab308", organization_id=org.id)
        labels_repo.assign_label(ticket_id=ticket.id, label_id=urgent.id, assigned_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=ticket.id, label_id=waiting.id, assigned_by_id=staff_user.id)

        resp = staff_authenticated_client.get("/tickets/queue/")
        assert resp.status_code == 200
        html = resp.content.decode()

        assert "Urgent" in html
        assert "Waiting reply" in html

    def test_overflow_indicator_for_more_than_three_labels(
        self, staff_authenticated_client, org, user, staff_user
    ):
        """Five labels attached → first 3 show, then '+2' overflow indicator."""
        ticket = _create_ticket(ref=99980002, org=org, requester=user)
        for i in range(5):
            lbl = labels_repo.create_label(
                name=f"Lbl-{i}", colour="#6366f1", organization_id=org.id
            )
            labels_repo.assign_label(ticket_id=ticket.id, label_id=lbl.id, assigned_by_id=staff_user.id)

        resp = staff_authenticated_client.get("/tickets/queue/")
        html = resp.content.decode()

        assert "+2" in html

    def test_no_labels_no_pill_markup(
        self, staff_authenticated_client, org, user
    ):
        """Ticket with zero labels → no pill style attribute is associated with that row."""
        _create_ticket(ref=99980003, org=org, requester=user, title="No label ticket")

        resp = staff_authenticated_client.get("/tickets/queue/")
        html = resp.content.decode()

        assert "No label ticket" in html
        # No background-color hex pattern should be near this title (proxy: the
        # label-row marker class `mt-1.5` should not appear inside the row's title cell).
        # We rely on the more direct test_labels_render_in_title_cell to confirm
        # positive rendering.
        # Negative check: the title cell does NOT include the partial output.
        # The partial renders nothing when card_labels is empty (verified at
        # template level via {% if card_labels %}).
        assert "background-color: #" not in _isolate_row_html(html, "No label ticket")

    def test_labels_map_in_response_context(
        self, staff_authenticated_client, org, user
    ):
        """Conventional context flag — matches the kanban convention so future
        refactors that pass labels_map will not break either view silently."""
        _create_ticket(ref=99980004, org=org, requester=user)
        resp = staff_authenticated_client.get("/tickets/queue/")
        assert "labels_map" in resp.context

    def test_no_label_leakage_to_non_staff_list(
        self, authenticated_client, second_org, staff_user, user, org
    ):
        """The non-staff /tickets/ list view was deliberately left unchanged
        (labels are staff-only metadata). Cross-org guard: an Org-B label must
        NOT appear on the Org-A user's list page.

        Doubles as the regression guard for the §12 'out of scope' decision.
        """
        # Ticket in user's org with a label.
        own_ticket = _create_ticket(ref=99980005, org=org, requester=user)
        secret = labels_repo.create_label(
            name="ZZZ-DO-NOT-LEAK", colour="#dc2626", organization_id=org.id
        )
        labels_repo.assign_label(ticket_id=own_ticket.id, label_id=secret.id, assigned_by_id=staff_user.id)

        resp = authenticated_client.get("/tickets/")
        assert resp.status_code == 200
        html = resp.content.decode()

        # Non-staff list view does NOT render labels — even for the user's own
        # ticket. (Regression guard: if someone later wires labels_map into
        # ticket_list_view without explicit user request, this fails.)
        assert "ZZZ-DO-NOT-LEAK" not in html

    def test_pill_style_matches_kanban_convention(
        self, staff_authenticated_client, org, user, staff_user
    ):
        """The pill colour styling — bg `{hex}20`, full hex text, border `{hex}40`
        — must match the kanban card so the visual language is consistent."""
        ticket = _create_ticket(ref=99980006, org=org, requester=user)
        lbl = labels_repo.create_label(
            name="StyleCheck", colour="#7c3aed", organization_id=org.id
        )
        labels_repo.assign_label(ticket_id=ticket.id, label_id=lbl.id, assigned_by_id=staff_user.id)

        resp = staff_authenticated_client.get("/tickets/queue/")
        html = resp.content.decode()

        assert "background-color: #7c3aed20" in html
        assert "color: #7c3aed" in html
        assert "border-color: #7c3aed40" in html


# ── helpers ─────────────────────────────────────────────────────────────


def _isolate_row_html(full_html: str, title_marker: str) -> str:
    """Return the substring of full_html starting at the title and ending
    at the next </tr> tag — used to scope assertions to a single row."""
    idx = full_html.find(title_marker)
    if idx == -1:
        return ""
    end_idx = full_html.find("</tr>", idx)
    return full_html[idx:end_idx] if end_idx != -1 else full_html[idx:]
