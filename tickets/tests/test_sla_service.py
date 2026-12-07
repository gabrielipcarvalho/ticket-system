"""Pure unit tests for SLA computation service — no DB required."""

from datetime import datetime, timedelta, timezone

import pytest

from tickets.constants.sla import SlaStatus
from tickets.services.sla import (
    compute_first_response_sla,
    compute_resolution_sla,
    compute_sla_summary,
)

# Baseline timestamps
BASE = datetime(2026, 3, 15, 10, 0, 0, tzinfo=timezone.utc)


# ── First Response SLA ──────────────────────────────────────────────


class TestFirstResponseSla:
    def test_on_track(self):
        """Ticket created 1 hour ago, medium urgency (12h limit) — on track."""
        now = BASE + timedelta(hours=1)
        result = compute_first_response_sla(
            urgency="medium", created_at=BASE, triaged_at=None, now=now,
        )
        assert result == SlaStatus.ON_TRACK

    def test_at_risk(self):
        """Ticket created 10 hours ago, medium urgency (12h limit, 80% = 9.6h) — at risk."""
        now = BASE + timedelta(hours=10)
        result = compute_first_response_sla(
            urgency="medium", created_at=BASE, triaged_at=None, now=now,
        )
        assert result == SlaStatus.AT_RISK

    def test_breached(self):
        """Ticket created 13 hours ago, medium urgency (12h limit) — breached."""
        now = BASE + timedelta(hours=13)
        result = compute_first_response_sla(
            urgency="medium", created_at=BASE, triaged_at=None, now=now,
        )
        assert result == SlaStatus.BREACHED

    def test_met_via_triage(self):
        """Ticket triaged within limit — met."""
        triaged_at = BASE + timedelta(hours=2)
        result = compute_first_response_sla(
            urgency="medium", created_at=BASE, triaged_at=triaged_at, now=triaged_at,
        )
        assert result == SlaStatus.MET

    def test_breached_late_triage(self):
        """Ticket triaged after limit — breached."""
        triaged_at = BASE + timedelta(hours=15)
        result = compute_first_response_sla(
            urgency="medium", created_at=BASE, triaged_at=triaged_at, now=triaged_at,
        )
        assert result == SlaStatus.BREACHED

    def test_unknown_urgency(self):
        """Unknown urgency returns NOT_APPLICABLE."""
        result = compute_first_response_sla(
            urgency="unknown", created_at=BASE, triaged_at=None, now=BASE,
        )
        assert result == SlaStatus.NOT_APPLICABLE

    def test_boundary_exactly_at_80_percent(self):
        """Exactly at 80% threshold boundary — should be AT_RISK."""
        # Medium: 12h limit, 80% = 9.6h = 9h 36m
        now = BASE + timedelta(hours=9, minutes=36)
        result = compute_first_response_sla(
            urgency="medium", created_at=BASE, triaged_at=None, now=now,
        )
        assert result == SlaStatus.AT_RISK

    def test_boundary_just_below_80_percent(self):
        """Just below 80% threshold — should be ON_TRACK."""
        # Medium: 12h limit, 80% = 9h 36m, test at 9h 35m
        now = BASE + timedelta(hours=9, minutes=35)
        result = compute_first_response_sla(
            urgency="medium", created_at=BASE, triaged_at=None, now=now,
        )
        assert result == SlaStatus.ON_TRACK

    def test_boundary_exactly_at_limit_no_triage(self):
        """Elapsed exactly at the limit without triage — BREACHED."""
        # Critical: 1h limit, elapsed = exactly 1h
        now = BASE + timedelta(hours=1)
        result = compute_first_response_sla(
            urgency="critical", created_at=BASE, triaged_at=None, now=now,
        )
        assert result == SlaStatus.BREACHED

    def test_boundary_triaged_exactly_at_limit(self):
        """Triaged at exactly the limit — MET (<=)."""
        # Critical: 1h limit, triaged_at = exactly 1h after creation
        triaged = BASE + timedelta(hours=1)
        result = compute_first_response_sla(
            urgency="critical", created_at=BASE, triaged_at=triaged, now=triaged,
        )
        assert result == SlaStatus.MET


# ── Resolution SLA ──────────────────────────────────────────────────


class TestResolutionSla:
    def test_on_track(self):
        """Ticket created 1 hour ago, medium urgency (48h limit) — on track."""
        now = BASE + timedelta(hours=1)
        result = compute_resolution_sla(
            urgency="medium", created_at=BASE, resolved_at=None, status="in_progress", now=now,
        )
        assert result == SlaStatus.ON_TRACK

    def test_at_risk(self):
        """Ticket created 40 hours ago, medium urgency (48h, 80%=38.4h) — at risk."""
        now = BASE + timedelta(hours=40)
        result = compute_resolution_sla(
            urgency="medium", created_at=BASE, resolved_at=None, status="in_progress", now=now,
        )
        assert result == SlaStatus.AT_RISK

    def test_breached(self):
        """Ticket created 50 hours ago, medium urgency (48h limit) — breached."""
        now = BASE + timedelta(hours=50)
        result = compute_resolution_sla(
            urgency="medium", created_at=BASE, resolved_at=None, status="in_progress", now=now,
        )
        assert result == SlaStatus.BREACHED

    def test_met(self):
        """Ticket resolved within limit — met."""
        resolved_at = BASE + timedelta(hours=20)
        result = compute_resolution_sla(
            urgency="medium", created_at=BASE, resolved_at=resolved_at, status="resolved", now=resolved_at,
        )
        assert result == SlaStatus.MET

    def test_breached_late_resolution(self):
        """Ticket resolved after limit — breached."""
        resolved_at = BASE + timedelta(hours=60)
        result = compute_resolution_sla(
            urgency="medium", created_at=BASE, resolved_at=resolved_at, status="resolved", now=resolved_at,
        )
        assert result == SlaStatus.BREACHED

    def test_unknown_urgency(self):
        """Unknown urgency returns NOT_APPLICABLE."""
        result = compute_resolution_sla(
            urgency="unknown", created_at=BASE, resolved_at=None, status="new", now=BASE,
        )
        assert result == SlaStatus.NOT_APPLICABLE


# ── SLA Summary ─────────────────────────────────────────────────────


class TestSlaSummary:
    def test_overall_picks_worst(self):
        """Overall should be the worst of first response and resolution."""
        # First response: breached (13h into 12h limit)
        # Resolution: on track (13h into 48h limit)
        now = BASE + timedelta(hours=13)
        summary = compute_sla_summary(
            urgency="medium", created_at=BASE, triaged_at=None,
            resolved_at=None, status="new", now=now,
        )
        assert summary["first_response"] == SlaStatus.BREACHED
        assert summary["resolution"] == SlaStatus.ON_TRACK
        assert summary["overall"] == SlaStatus.BREACHED

    def test_legacy_data_non_new_null_triaged(self):
        """Non-NEW ticket with null triaged_at => first_response NOT_APPLICABLE."""
        now = BASE + timedelta(hours=5)
        summary = compute_sla_summary(
            urgency="medium", created_at=BASE, triaged_at=None,
            resolved_at=None, status="in_progress", now=now,
        )
        assert summary["first_response"] == SlaStatus.NOT_APPLICABLE
        assert summary["resolution"] == SlaStatus.ON_TRACK

    def test_limits_populated(self):
        """Limits should match SLA_THRESHOLDS for the urgency."""
        summary = compute_sla_summary(
            urgency="high", created_at=BASE, triaged_at=None,
            resolved_at=None, status="new", now=BASE,
        )
        assert summary["first_response_limit"] == timedelta(hours=4)
        assert summary["resolution_limit"] == timedelta(hours=24)

    def test_limits_none_for_unknown_urgency(self):
        """Unknown urgency should have None limits."""
        summary = compute_sla_summary(
            urgency="unknown", created_at=BASE, triaged_at=None,
            resolved_at=None, status="new", now=BASE,
        )
        assert summary["first_response_limit"] is None
        assert summary["resolution_limit"] is None

    def test_elapsed_uses_triaged_at_when_present(self):
        """first_response_elapsed uses triaged_at when set."""
        triaged_at = BASE + timedelta(hours=3)
        now = BASE + timedelta(hours=10)
        summary = compute_sla_summary(
            urgency="medium", created_at=BASE, triaged_at=triaged_at,
            resolved_at=None, status="in_progress", now=now,
        )
        assert summary["first_response_elapsed"] == timedelta(hours=3)
        assert summary["resolution_elapsed"] == timedelta(hours=10)

    def test_elapsed_uses_now_when_no_triaged_at(self):
        """first_response_elapsed uses now when triaged_at is None."""
        now = BASE + timedelta(hours=5)
        summary = compute_sla_summary(
            urgency="medium", created_at=BASE, triaged_at=None,
            resolved_at=None, status="new", now=now,
        )
        assert summary["first_response_elapsed"] == timedelta(hours=5)


# ── Parameterized across urgency levels ─────────────────────────────


@pytest.mark.parametrize("urgency,fr_limit_h,res_limit_h", [
    ("critical", 1, 8),
    ("high", 4, 24),
    ("medium", 12, 48),
    ("low", 24, 72),
])
class TestAllUrgencyLevels:
    def test_on_track_within_limits(self, urgency, fr_limit_h, res_limit_h):
        """All urgency levels: on track when well within limits."""
        now = BASE + timedelta(minutes=10)
        summary = compute_sla_summary(
            urgency=urgency, created_at=BASE, triaged_at=None,
            resolved_at=None, status="new", now=now,
        )
        assert summary["first_response"] == SlaStatus.ON_TRACK
        assert summary["resolution"] == SlaStatus.ON_TRACK

    def test_breached_beyond_limits(self, urgency, fr_limit_h, res_limit_h):
        """All urgency levels: breached when beyond both limits."""
        now = BASE + timedelta(hours=res_limit_h + 1)
        summary = compute_sla_summary(
            urgency=urgency, created_at=BASE, triaged_at=None,
            resolved_at=None, status="new", now=now,
        )
        assert summary["first_response"] == SlaStatus.BREACHED
        assert summary["resolution"] == SlaStatus.BREACHED
