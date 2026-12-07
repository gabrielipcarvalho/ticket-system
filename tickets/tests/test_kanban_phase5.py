"""Pure unit tests for Phase 5 — Swimlanes & WIP Limits — 10 tests."""

from datetime import datetime, timezone
from uuid import uuid4

from tickets.services.kanban import build_board
from tickets.types.repo_dto import OrganizationSummary, StaffUserSummary, TicketDetail


def _make_ticket(**overrides) -> TicketDetail:
    defaults = dict(
        id=uuid4(), reference_number=10000000, title="Test",
        description="Test", pathway="issue", category="", subcategory="",
        status="new", urgency="unset", requester_id=uuid4(),
        organization_id=None, assignee_id=None, opened_on_behalf=False,
        ai_triage=None, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc), resolved_at=None,
    )
    defaults.update(overrides)
    return TicketDetail(**defaults)


class TestServiceLineSwimlane:
    def test_service_line_swimlane_groups(self):
        t1 = _make_ticket(service_line="product")
        t2 = _make_ticket(service_line="it_general")
        t3 = _make_ticket(service_line="")
        board = build_board(
            tickets=[t1, t2, t3], column_mode="status", swimlane_mode="service_line",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        sw_keys = [s.key for s in board.swimlanes]
        assert "product" in sw_keys
        assert "it_general" in sw_keys
        assert "not_set" in sw_keys

    def test_service_line_empty_lanes_hidden(self):
        t1 = _make_ticket(service_line="it_general")
        board = build_board(
            tickets=[t1], column_mode="status", swimlane_mode="service_line",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        sw_keys = [s.key for s in board.swimlanes]
        assert "it_general" in sw_keys
        assert "product" not in sw_keys


class TestSlaSwimlane:
    def test_sla_swimlane_groups(self):
        t1 = _make_ticket()
        t2 = _make_ticket()
        sla_map = {
            t1.id: {"overall": "breached"},
            t2.id: {"overall": "on_track"},
        }
        board = build_board(
            tickets=[t1, t2], column_mode="status", swimlane_mode="sla",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[], sla_map=sla_map,
        )
        sw_keys = [s.key for s in board.swimlanes]
        assert "breached" in sw_keys
        assert "on_track" in sw_keys

    def test_sla_swimlane_all_statuses_available(self):
        t1 = _make_ticket()
        sla_map = {t1.id: {"overall": "met"}}
        board = build_board(
            tickets=[t1], column_mode="status", swimlane_mode="sla",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[], sla_map=sla_map,
        )
        sw_keys = [s.key for s in board.swimlanes]
        assert "met" in sw_keys

    def test_sla_swimlane_no_sla_map(self):
        t1 = _make_ticket()
        board = build_board(
            tickets=[t1], column_mode="status", swimlane_mode="sla",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        sw_keys = [s.key for s in board.swimlanes]
        assert "n_a" in sw_keys


class TestWipLimits:
    def test_wip_not_exceeded(self):
        tickets = [_make_ticket(status="in_progress")]
        board = build_board(
            tickets=tickets, column_mode="status", swimlane_mode="none",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
            wip_config={"status": {"in_progress": 15}},
        )
        ip_col = next(h for h in board.column_headers if h.key == "in_progress")
        assert ip_col.wip_limit == 15
        assert not ip_col.wip_exceeded

    def test_wip_exceeded(self):
        tickets = [_make_ticket(status="in_progress") for _ in range(3)]
        board = build_board(
            tickets=tickets, column_mode="status", swimlane_mode="none",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
            wip_config={"status": {"in_progress": 2}},
        )
        ip_col = next(h for h in board.column_headers if h.key == "in_progress")
        assert ip_col.wip_exceeded
        assert ip_col.wip_limit == 2

    def test_wip_no_config(self):
        tickets = [_make_ticket(status="in_progress")]
        board = build_board(
            tickets=tickets, column_mode="status", swimlane_mode="none",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
        )
        ip_col = next(h for h in board.column_headers if h.key == "in_progress")
        assert ip_col.wip_limit is None
        assert not ip_col.wip_exceeded

    def test_wip_at_limit(self):
        tickets = [_make_ticket(status="in_progress") for _ in range(5)]
        board = build_board(
            tickets=tickets, column_mode="status", swimlane_mode="none",
            sort_key="urgency", sort_direction="desc",
            organizations=[], staff_users=[],
            wip_config={"status": {"in_progress": 5}},
        )
        ip_col = next(h for h in board.column_headers if h.key == "in_progress")
        assert not ip_col.wip_exceeded  # At limit, not over

    def test_wip_urgency_mode(self):
        tickets = [_make_ticket(urgency="critical") for _ in range(6)]
        board = build_board(
            tickets=tickets, column_mode="urgency", swimlane_mode="none",
            sort_key="created_at", sort_direction="desc",
            organizations=[], staff_users=[],
            wip_config={"urgency": {"critical": 5}},
        )
        crit_col = next(h for h in board.column_headers if h.key == "critical")
        assert crit_col.wip_exceeded
