"""Pure unit tests for tickets/services/kanban.py — no database required."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

from tickets.services.kanban import (
    ALL_SWIMLANE_CHOICES,
    VALID_SWIMLANES,
    annotate_disabled_swimlanes,
    build_board,
)
from tickets.types.repo_dto import OrganizationSummary, StaffUserSummary, TicketDetail


# ── Helpers ─────────────────────────────────────────────────────────


def _make_ticket(**overrides) -> TicketDetail:
    """Create a minimal TicketDetail with sane defaults."""
    defaults = dict(
        id=uuid4(),
        reference_number=10000000,
        title="Test ticket",
        description="Test description",
        pathway="issue",
        category="",
        subcategory="",
        status="new",
        urgency="unset",
        requester_id=uuid4(),
        organization_id=None,
        assignee_id=None,
        opened_on_behalf=False,
        ai_triage=None,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        resolved_at=None,
    )
    defaults.update(overrides)
    return TicketDetail(**defaults)


def _make_org(id: UUID | None = None, name: str = "Org") -> OrganizationSummary:
    return OrganizationSummary(
        id=id or uuid4(),
        name=name,
        slug=name.lower().replace(" ", "-"),
        tier="client",
        client_profile="standard",
        allowed_email_domains=[],
        product_instance_url=None,
        is_active=True,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def _make_staff(id: UUID | None = None, name: str = "Staff User") -> StaffUserSummary:
    return StaffUserSummary(
        id=id or uuid4(),
        full_name=name,
        email=f"{name.lower().replace(' ', '.')}@example.com",
    )


_DEFAULT_KWARGS = dict(
    column_mode="status",
    swimlane_mode="none",
    sort_key="urgency",
    sort_direction="desc",
    organizations=[],
    staff_users=[],
)


# ── Status Column Tests ────────────────────────────────────────────


class TestStatusColumns:
    def test_build_board_status_columns(self):
        """Status mode produces 4 columns in lifecycle order."""
        tickets = [
            _make_ticket(status="new"),
            _make_ticket(status="triaged"),
            _make_ticket(status="in_progress"),
            _make_ticket(status="resolved"),
        ]
        board = build_board(tickets=tickets, **_DEFAULT_KWARGS)
        assert board.column_mode == "status"
        assert len(board.column_headers) == 4
        keys = [c.key for c in board.column_headers]
        assert keys == ["new", "triaged", "in_progress", "resolved"]

    def test_build_board_status_empty_columns(self):
        """Empty statuses still produce columns."""
        tickets = [_make_ticket(status="new")]
        board = build_board(tickets=tickets, **_DEFAULT_KWARGS)
        assert len(board.column_headers) == 4
        counts = {c.key: c.count for c in board.column_headers}
        assert counts["new"] == 1
        assert counts["triaged"] == 0
        assert counts["in_progress"] == 0
        assert counts["resolved"] == 0


# ── Org Column Tests ───────────────────────────────────────────────


class TestOrgColumns:
    def test_build_board_org_columns(self):
        """Org mode produces one column per org with matching tickets, alphabetical."""
        org_a_id = uuid4()
        org_b_id = uuid4()
        orgs = [_make_org(id=org_a_id, name="Alpha Corp"), _make_org(id=org_b_id, name="Beta Inc")]
        tickets = [
            _make_ticket(organization_id=org_a_id),
            _make_ticket(organization_id=org_b_id),
            _make_ticket(organization_id=org_b_id),
        ]
        board = build_board(
            tickets=tickets, column_mode="org", swimlane_mode="none",
            sort_key="urgency", sort_direction="desc",
            organizations=orgs, staff_users=[],
        )
        assert board.column_mode == "org"
        keys = [c.key for c in board.column_headers]
        assert keys[0] == str(org_a_id)  # Alpha before Beta
        assert keys[1] == str(org_b_id)
        assert board.column_headers[0].count == 1
        assert board.column_headers[1].count == 2

    def test_build_board_org_unlinked_bucket(self):
        """Tickets with no org go to 'Unlinked' bucket, last."""
        org_id = uuid4()
        orgs = [_make_org(id=org_id, name="Test Org")]
        tickets = [
            _make_ticket(organization_id=org_id),
            _make_ticket(organization_id=None),
        ]
        board = build_board(
            tickets=tickets, column_mode="org", swimlane_mode="none",
            sort_key="urgency", sort_direction="desc",
            organizations=orgs, staff_users=[],
        )
        keys = [c.key for c in board.column_headers]
        assert keys[-1] == "unlinked"
        assert board.column_headers[-1].label == "Unlinked"


# ── Urgency Column Tests ──────────────────────────────────────────


class TestUrgencyColumns:
    def test_build_board_urgency_columns(self):
        """Urgency mode produces 5 columns in severity descending order."""
        tickets = [
            _make_ticket(urgency="critical"),
            _make_ticket(urgency="low"),
        ]
        board = build_board(
            tickets=tickets, column_mode="urgency", swimlane_mode="none",
            sort_key="created_at", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        keys = [c.key for c in board.column_headers]
        assert keys == ["critical", "high", "medium", "low", "unset"]

    def test_build_board_urgency_empty_included(self):
        """Unused urgency levels get empty columns."""
        tickets = [_make_ticket(urgency="medium")]
        board = build_board(
            tickets=tickets, column_mode="urgency", swimlane_mode="none",
            sort_key="created_at", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        assert len(board.column_headers) == 5
        counts = {c.key: c.count for c in board.column_headers}
        assert counts["medium"] == 1
        assert counts["critical"] == 0


# ── Swimlane Tests ─────────────────────────────────────────────────


class TestSwimlanes:
    def test_swimlane_urgency(self):
        """Tickets split by urgency within each column."""
        tickets = [
            _make_ticket(status="new", urgency="high"),
            _make_ticket(status="new", urgency="low"),
            _make_ticket(status="triaged", urgency="high"),
        ]
        board = build_board(
            tickets=tickets, column_mode="status", swimlane_mode="urgency",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        assert board.swimlane_mode == "urgency"
        # Should have swimlane rows for high and low (non-empty only)
        sw_keys = [s.key for s in board.swimlanes]
        assert "high" in sw_keys
        assert "low" in sw_keys

    def test_swimlane_org(self):
        """Tickets split by org within each column."""
        org_id = uuid4()
        orgs = [_make_org(id=org_id, name="Test")]
        tickets = [
            _make_ticket(status="new", organization_id=org_id),
            _make_ticket(status="new", organization_id=None),
        ]
        board = build_board(
            tickets=tickets, column_mode="status", swimlane_mode="org",
            sort_key="urgency", sort_direction="desc",
            organizations=orgs, staff_users=[],
        )
        sw_keys = [s.key for s in board.swimlanes]
        assert str(org_id) in sw_keys
        assert "unlinked" in sw_keys

    def test_swimlane_assignee(self):
        """Tickets split by assignee, unassigned first."""
        staff_id = uuid4()
        staff = [_make_staff(id=staff_id, name="Alice")]
        tickets = [
            _make_ticket(status="triaged", assignee_id=staff_id),
            _make_ticket(status="triaged", assignee_id=None),
        ]
        board = build_board(
            tickets=tickets, column_mode="status", swimlane_mode="assignee",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=staff,
        )
        sw_keys = [s.key for s in board.swimlanes]
        assert sw_keys[0] == "unassigned"  # Unassigned first
        assert str(staff_id) in sw_keys

    def test_swimlane_status(self):
        """Tickets split by status within each column (when column is org mode)."""
        org_id = uuid4()
        orgs = [_make_org(id=org_id, name="Test")]
        tickets = [
            _make_ticket(status="new", organization_id=org_id),
            _make_ticket(status="triaged", organization_id=org_id),
        ]
        board = build_board(
            tickets=tickets, column_mode="org", swimlane_mode="status",
            sort_key="urgency", sort_direction="desc",
            organizations=orgs, staff_users=[],
        )
        sw_keys = [s.key for s in board.swimlanes]
        assert "new" in sw_keys
        assert "triaged" in sw_keys

    def test_swimlane_same_as_column_defaults_to_none(self):
        """If swimlane == column mode, falls back to none."""
        tickets = [_make_ticket(status="new")]
        board = build_board(
            tickets=tickets, column_mode="status", swimlane_mode="status",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        assert board.swimlane_mode == "none"


# ── Sort Tests ──────────────────────────────────────────────────────


class TestSorting:
    def test_sort_urgency_desc(self):
        """Critical tickets first when sorting urgency descending."""
        t_low = _make_ticket(status="new", urgency="low")
        t_crit = _make_ticket(status="new", urgency="critical")
        board = build_board(
            tickets=[t_low, t_crit], column_mode="status", swimlane_mode="none",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        new_col = board.swimlanes[0].columns[0]
        # First ticket in the column should be critical
        assert new_col.ticket_ids[0] == str(t_crit.id)

    def test_sort_urgency_asc(self):
        """Low tickets first when sorting urgency ascending."""
        t_low = _make_ticket(status="new", urgency="low")
        t_crit = _make_ticket(status="new", urgency="critical")
        board = build_board(
            tickets=[t_low, t_crit], column_mode="status", swimlane_mode="none",
            sort_key="urgency", sort_direction="asc",
            organizations=[], staff_users=[],
        )
        new_col = board.swimlanes[0].columns[0]
        assert new_col.ticket_ids[0] == str(t_low.id)

    def test_sort_created_at_desc(self):
        """Newest first when sorting by created_at descending."""
        t_old = _make_ticket(status="new", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        t_new = _make_ticket(status="new", created_at=datetime(2026, 6, 1, tzinfo=timezone.utc))
        board = build_board(
            tickets=[t_old, t_new], column_mode="status", swimlane_mode="none",
            sort_key="created_at", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        new_col = board.swimlanes[0].columns[0]
        assert new_col.ticket_ids[0] == str(t_new.id)

    def test_sort_created_at_asc(self):
        """Oldest first when sorting by created_at ascending."""
        t_old = _make_ticket(status="new", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        t_new = _make_ticket(status="new", created_at=datetime(2026, 6, 1, tzinfo=timezone.utc))
        board = build_board(
            tickets=[t_old, t_new], column_mode="status", swimlane_mode="none",
            sort_key="created_at", sort_direction="asc",
            organizations=[], staff_users=[],
        )
        new_col = board.swimlanes[0].columns[0]
        assert new_col.ticket_ids[0] == str(t_old.id)

    def test_sort_title_asc(self):
        """Alphabetical sorting by title."""
        t_b = _make_ticket(status="new", title="Bravo")
        t_a = _make_ticket(status="new", title="Alpha")
        board = build_board(
            tickets=[t_b, t_a], column_mode="status", swimlane_mode="none",
            sort_key="title", sort_direction="asc",
            organizations=[], staff_users=[],
        )
        new_col = board.swimlanes[0].columns[0]
        assert new_col.ticket_ids[0] == str(t_a.id)

    def test_sort_per_bucket(self):
        """Sort applies within each swimlane bucket independently."""
        staff_id = uuid4()
        staff = [_make_staff(id=staff_id, name="Alice")]
        t1 = _make_ticket(status="new", urgency="low", assignee_id=None)
        t2 = _make_ticket(status="new", urgency="high", assignee_id=None)
        t3 = _make_ticket(status="new", urgency="medium", assignee_id=staff_id)
        board = build_board(
            tickets=[t1, t2, t3], column_mode="status", swimlane_mode="assignee",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=staff,
        )
        # Unassigned bucket should have high first, then low
        unassigned = next(s for s in board.swimlanes if s.key == "unassigned")
        new_col = unassigned.columns[0]  # "new" column
        assert new_col.ticket_ids[0] == str(t2.id)  # high
        assert new_col.ticket_ids[1] == str(t1.id)  # low


# ── Edge Cases ──────────────────────────────────────────────────────


class TestEdgeCases:
    def test_all_tickets_assigned_to_exactly_one_column(self):
        """No duplicates, no orphans — every ticket appears exactly once."""
        tickets = [
            _make_ticket(status="new"),
            _make_ticket(status="triaged"),
            _make_ticket(status="in_progress"),
            _make_ticket(status="resolved"),
            _make_ticket(status="new"),
        ]
        board = build_board(tickets=tickets, **_DEFAULT_KWARGS)
        all_ids = []
        for sw in board.swimlanes:
            for col in sw.columns:
                all_ids.extend(col.ticket_ids)
        assert len(all_ids) == 5
        assert len(set(all_ids)) == 5  # No duplicates

    def test_invalid_column_mode_defaults_to_status(self):
        """Invalid column_mode falls back to status."""
        tickets = [_make_ticket()]
        board = build_board(
            tickets=tickets, column_mode="invalid", swimlane_mode="none",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        assert board.column_mode == "status"

    def test_invalid_swimlane_defaults_to_none(self):
        """Invalid swimlane_mode falls back to none."""
        tickets = [_make_ticket()]
        board = build_board(
            tickets=tickets, column_mode="status", swimlane_mode="invalid",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        assert board.swimlane_mode == "none"


def test_annotate_disabled_swimlanes_marks_column_axis_disabled():
    """annotate_disabled_swimlanes flags swimlane choices not in the valid set as disabled."""
    valid = VALID_SWIMLANES["status"]  # column_mode=status → 'status' is NOT a valid swimlane
    annotated = annotate_disabled_swimlanes(ALL_SWIMLANE_CHOICES, valid)

    assert ("status", "Status", True) in annotated, "status must be marked disabled when columns are by status"
    assert ("none", "None", False) in annotated, "none is always a valid swimlane"
    assert ("assignee", "Assignee", False) in annotated, "assignee must be valid when columns=status"
    # Every entry is a 3-tuple (value, label, disabled-bool)
    for entry in annotated:
        assert len(entry) == 3
        assert isinstance(entry[2], bool)
