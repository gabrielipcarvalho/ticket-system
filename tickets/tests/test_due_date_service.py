"""Pure unit tests for tickets/services/due_date.py — 10 tests, no database."""

from datetime import datetime, timedelta, timezone

from tickets.services.due_date import compute_due_date_status, compute_staleness_level


_NOW = datetime(2026, 3, 21, 12, 0, 0, tzinfo=timezone.utc)


class TestDueDateStatus:
    def test_none_when_no_due_date(self):
        assert compute_due_date_status(due_date=None, resolved_at=None, status="new", now=_NOW) == "none"

    def test_overdue_past_due_date(self):
        due = _NOW - timedelta(hours=2)
        assert compute_due_date_status(due_date=due, resolved_at=None, status="in_progress", now=_NOW) == "overdue"

    def test_approaching_within_24h(self):
        due = _NOW + timedelta(hours=12)
        assert compute_due_date_status(due_date=due, resolved_at=None, status="in_progress", now=_NOW) == "approaching"

    def test_on_time_more_than_24h(self):
        due = _NOW + timedelta(days=5)
        assert compute_due_date_status(due_date=due, resolved_at=None, status="triaged", now=_NOW) == "on_time"

    def test_met_resolved_before_due(self):
        due = _NOW + timedelta(days=1)
        resolved = _NOW - timedelta(hours=1)
        assert compute_due_date_status(due_date=due, resolved_at=resolved, status="resolved", now=_NOW) == "met"

    def test_overdue_resolved_after_due(self):
        due = _NOW - timedelta(days=2)
        resolved = _NOW - timedelta(days=1)
        assert compute_due_date_status(due_date=due, resolved_at=resolved, status="resolved", now=_NOW) == "overdue"


class TestStalenessLevel:
    def test_fresh_recent_activity(self):
        la = _NOW - timedelta(hours=6)
        assert compute_staleness_level(last_activity=la, status="in_progress", now=_NOW) == "fresh"

    def test_aging_1_to_3_days(self):
        la = _NOW - timedelta(days=2)
        assert compute_staleness_level(last_activity=la, status="in_progress", now=_NOW) == "aging"

    def test_stale_3_to_7_days(self):
        la = _NOW - timedelta(days=5)
        assert compute_staleness_level(last_activity=la, status="in_progress", now=_NOW) == "stale"

    def test_dormant_over_7_days(self):
        la = _NOW - timedelta(days=10)
        assert compute_staleness_level(last_activity=la, status="in_progress", now=_NOW) == "dormant"

    def test_resolved_always_fresh(self):
        la = _NOW - timedelta(days=30)
        assert compute_staleness_level(last_activity=la, status="resolved", now=_NOW) == "fresh"

    def test_none_activity_returns_fresh(self):
        assert compute_staleness_level(last_activity=None, status="new", now=_NOW) == "fresh"
