"""Kanban multi-assignee swimlane tests.

Pure-service tests against `tickets/services/kanban.py`. No DB.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from tickets.services.kanban import (
    _swimlane_key_for_ticket,
    _swimlane_keys,
    _ticket_in_swimlane,
    build_board,
)
from tickets.types.repo_dto import (
    AssigneeInfo,
    OrganizationSummary,
    StaffUserSummary,
    TicketDetail,
)


def _make_ticket(*, assignees=None, assignee_id=None, **overrides) -> TicketDetail:
    defaults = dict(
        id=uuid4(),
        reference_number=10000000,
        title="Multi-assignee swimlane test",
        description="x",
        pathway="issue",
        category="",
        subcategory="",
        status="in_progress",
        urgency="medium",
        requester_id=uuid4(),
        organization_id=None,
        assignee_id=assignee_id,
        opened_on_behalf=False,
        ai_triage=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
        resolved_at=None,
        assignees=assignees or [],
    )
    defaults.update(overrides)
    return TicketDetail(**defaults)


def _make_assignee(user_id, ticket_id) -> AssigneeInfo:
    return AssigneeInfo(
        id=uuid4(),
        ticket_id=ticket_id,
        user_id=user_id,
        user_full_name=f"User-{str(user_id)[:4]}",
        user_email="x@example.com",
        user_role="staff",
        assigned_at=datetime.now(timezone.utc),
    )


def test_multi_assignee_ticket_appears_in_each_swimlane_row():
    """A ticket with three assignees registers under three distinct swimlane keys."""
    u1, u2, u3 = uuid4(), uuid4(), uuid4()
    tid = uuid4()
    t = _make_ticket(
        assignees=[_make_assignee(u1, tid), _make_assignee(u2, tid), _make_assignee(u3, tid)],
        assignee_id=u3,
        id=tid,
    )
    keys = _swimlane_key_for_ticket(t, "assignee")
    assert isinstance(keys, list)
    assert set(keys) == {str(u1), str(u2), str(u3)}
    # _ticket_in_swimlane returns True for every assignee's row
    for u in (u1, u2, u3):
        assert _ticket_in_swimlane(t, str(u), "assignee") is True


def test_unassigned_swimlane_renders_for_zero_assignee_tickets():
    t = _make_ticket(assignees=[], assignee_id=None)
    keys = _swimlane_key_for_ticket(t, "assignee")
    assert keys == ["unassigned"]
    assert _ticket_in_swimlane(t, "unassigned", "assignee") is True


def test_legacy_cache_only_ticket_renders_in_assignee_swimlane():
    """Empty assignees list + populated cache → uses cache fallback."""
    cached_user = uuid4()
    t = _make_ticket(assignees=[], assignee_id=cached_user)
    keys = _swimlane_key_for_ticket(t, "assignee")
    assert keys == [str(cached_user)]
    assert _ticket_in_swimlane(t, str(cached_user), "assignee") is True


def test_swimlane_keys_includes_all_assignees_in_axis():
    """`_swimlane_keys` enumerates every distinct assignee across tickets."""
    u1, u2, u3 = uuid4(), uuid4(), uuid4()
    tid_a, tid_b = uuid4(), uuid4()
    ticket_a = _make_ticket(
        id=tid_a,
        assignees=[_make_assignee(u1, tid_a), _make_assignee(u2, tid_a)],
        assignee_id=u2,
    )
    ticket_b = _make_ticket(
        id=tid_b,
        assignees=[_make_assignee(u3, tid_b)],
        assignee_id=u3,
    )
    staff_map = {str(u1): "Alice", str(u2): "Bob", str(u3): "Charlie"}
    keys = _swimlane_keys([ticket_a, ticket_b], "assignee", {}, staff_map)
    assert set(keys) == {str(u1), str(u2), str(u3)}
