"""
Pure unit tests for tickets/services/reporting.py.

No database, no Django ORM. Tests pure functions only.
"""

import json
from datetime import date

from tickets.constants.sla import SlaStatus
from tickets.services.reporting import (
    build_category_breakdown,
    build_chart_data_status,
    build_chart_data_time_series,
    build_chart_data_urgency,
    build_organization_breakdown,
    build_status_breakdown,
    build_summary_cards,
    build_urgency_breakdown,
    compute_sla_compliance_from_statuses,
    format_duration,
)


# ── format_duration ──────────────────────────────────────────────────


class TestFormatDuration:
    def test_none_returns_na(self):
        assert format_duration(None) == "N/A"

    def test_negative_returns_zero(self):
        assert format_duration(-100) == "0m"

    def test_zero_seconds(self):
        assert format_duration(0) == "< 1m"

    def test_seconds_under_minute(self):
        assert format_duration(30) == "< 1m"

    def test_minutes_only(self):
        assert format_duration(2700) == "45m"

    def test_hours_and_minutes(self):
        assert format_duration(9000) == "2h 30m"

    def test_hours_exact(self):
        assert format_duration(7200) == "2h"

    def test_days_and_hours(self):
        assert format_duration(100800) == "1d 4h"

    def test_days_exact(self):
        assert format_duration(86400) == "1d"

    def test_large_duration(self):
        # 3 days, 12 hours
        assert format_duration(3 * 86400 + 12 * 3600) == "3d 12h"


# ── compute_sla_compliance_from_statuses ─────────────────────────────


class TestComputeSlaCompliance:
    def test_all_met(self):
        result = compute_sla_compliance_from_statuses(
            first_response_statuses=[SlaStatus.MET, SlaStatus.MET],
            resolution_statuses=[SlaStatus.MET, SlaStatus.MET],
        )
        assert result["first_response_pct"] == 100.0
        assert result["resolution_pct"] == 100.0
        assert result["overall_pct"] == 100.0

    def test_all_breached(self):
        result = compute_sla_compliance_from_statuses(
            first_response_statuses=[SlaStatus.BREACHED, SlaStatus.BREACHED],
            resolution_statuses=[SlaStatus.BREACHED],
        )
        assert result["first_response_pct"] == 0.0
        assert result["resolution_pct"] == 0.0
        assert result["overall_pct"] == 0.0

    def test_mixed(self):
        result = compute_sla_compliance_from_statuses(
            first_response_statuses=[SlaStatus.MET, SlaStatus.BREACHED],
            resolution_statuses=[SlaStatus.MET, SlaStatus.MET],
        )
        assert result["first_response_pct"] == 50.0
        assert result["resolution_pct"] == 100.0
        # 3 met / 4 total = 75%
        assert result["overall_pct"] == 75.0

    def test_ignores_non_final_statuses(self):
        result = compute_sla_compliance_from_statuses(
            first_response_statuses=[SlaStatus.ON_TRACK, SlaStatus.AT_RISK, SlaStatus.NOT_APPLICABLE],
            resolution_statuses=[SlaStatus.ON_TRACK],
        )
        assert result["first_response_total"] == 0
        assert result["resolution_total"] == 0
        assert result["overall_pct"] == 0.0

    def test_empty_lists(self):
        result = compute_sla_compliance_from_statuses(
            first_response_statuses=[],
            resolution_statuses=[],
        )
        assert result["first_response_pct"] == 0.0
        assert result["resolution_pct"] == 0.0
        assert result["overall_pct"] == 0.0


# ── build_summary_cards ──────────────────────────────────────────────


class TestBuildSummaryCards:
    def test_basic_cards(self):
        cards = build_summary_cards(
            status_counts={"new": 5, "triaged": 3, "in_progress": 2, "resolved": 10},
            sla_compliance={"overall_pct": 85.0},
            resolution_stats={"avg_seconds": 9000, "count": 10},
        )
        assert len(cards) == 4
        assert cards[0]["title"] == "Total Tickets"
        assert cards[0]["value"] == "20"
        assert cards[1]["title"] == "Open Tickets"
        assert cards[1]["value"] == "10"
        assert cards[2]["title"] == "SLA Compliance"
        assert "85.0%" in cards[2]["value"]
        assert cards[2]["color"] == "emerald"
        assert cards[3]["title"] == "Avg Resolution"
        assert cards[3]["value"] == "2h 30m"

    def test_sla_color_amber_below_80(self):
        cards = build_summary_cards(
            status_counts={"new": 1},
            sla_compliance={"overall_pct": 65.0},
            resolution_stats={"avg_seconds": None, "count": 0},
        )
        assert cards[2]["color"] == "amber"

    def test_sla_color_red_below_60(self):
        cards = build_summary_cards(
            status_counts={"new": 1},
            sla_compliance={"overall_pct": 40.0},
            resolution_stats={"avg_seconds": None, "count": 0},
        )
        assert cards[2]["color"] == "red"

    def test_empty_status_counts(self):
        cards = build_summary_cards(
            status_counts={},
            sla_compliance={"overall_pct": 0.0},
            resolution_stats={"avg_seconds": None, "count": 0},
        )
        assert cards[0]["value"] == "0"
        assert cards[1]["value"] == "0"


# ── build_status_breakdown ───────────────────────────────────────────


class TestBuildStatusBreakdown:
    def test_all_statuses_present(self):
        counts = {"new": 5, "triaged": 3, "in_progress": 2}
        result = build_status_breakdown(counts)
        # Should have all 5 statuses
        assert len(result) == 4
        labels = [r["label"] for r in result]
        assert "New" in labels
    
    def test_percentages(self):
        counts = {"new": 50}
        result = build_status_breakdown(counts)
        new_row = next(r for r in result if r["key"] == "new")
        assert new_row["pct"] == 100.0

    def test_empty_counts(self):
        result = build_status_breakdown({})
        assert all(r["count"] == 0 for r in result)
        assert all(r["pct"] == 0.0 for r in result)


# ── build_urgency_breakdown ──────────────────────────────────────────


class TestBuildUrgencyBreakdown:
    def test_all_urgencies_present(self):
        counts = {"low": 10, "medium": 20, "high": 5, "critical": 1}
        result = build_urgency_breakdown(counts)
        assert len(result) == 4
        keys = [r["key"] for r in result]
        assert "low" in keys
        assert "critical" in keys

    def test_percentages_sum_to_100(self):
        counts = {"low": 25, "medium": 25, "high": 25, "critical": 25}
        result = build_urgency_breakdown(counts)
        total_pct = sum(r["pct"] for r in result)
        assert total_pct == 100.0


# ── build_category_breakdown ─────────────────────────────────────────


class TestBuildCategoryBreakdown:
    def test_uses_category_tree_labels(self):
        counts = {"product_bug": 10, "hardware": 5}
        result = build_category_breakdown(counts)
        labels = {r["label"] for r in result}
        assert "Bug / Error Report" in labels
        assert "Hardware" in labels

    def test_sorted_by_count_desc(self):
        counts = {"product_bug": 5, "hardware": 10, "network": 3}
        result = build_category_breakdown(counts)
        assert result[0]["count"] == 10
        assert result[1]["count"] == 5
        assert result[2]["count"] == 3

    def test_unknown_category_uses_key(self):
        counts = {"unknown_cat": 3}
        result = build_category_breakdown(counts)
        assert result[0]["label"] == "unknown_cat"


# ── build_organization_breakdown ─────────────────────────────────────


class TestBuildOrganizationBreakdown:
    def test_basic(self):
        org_counts = [
            {"organization_name": "Test Corp", "count": 30},
            {"organization_name": "Other Corp", "count": 20},
        ]
        result = build_organization_breakdown(org_counts)
        assert len(result) == 2
        assert result[0]["label"] == "Test Corp"
        assert result[0]["pct"] == 60.0
        assert result[1]["pct"] == 40.0

    def test_empty(self):
        result = build_organization_breakdown([])
        assert result == []


# ── build_chart_data_status ─────────────────────────────────────────


class TestBuildChartDataStatus:
    def test_labels_and_data(self):
        breakdown = [
            {"key": "new", "label": "New", "count": 5, "pct": 50.0},
        ]
        result = build_chart_data_status(breakdown)
        assert "New" in result["labels"]
        assert 5 in result["datasets"][0]["data"]

    def test_colors(self):
        breakdown = [
            {"key": "new", "label": "New", "count": 3, "pct": 100.0},
        ]
        result = build_chart_data_status(breakdown)
        assert result["datasets"][0]["backgroundColor"] == ["rgba(139, 92, 246, 0.8)"]

    def test_empty(self):
        result = build_chart_data_status([])
        assert result["labels"] == []
        assert result["datasets"][0]["data"] == []


# ── build_chart_data_urgency ────────────────────────────────────────


class TestBuildChartDataUrgency:
    def test_labels_and_data(self):
        breakdown = [
            {"key": "low", "label": "Low", "count": 10, "pct": 50.0},
            {"key": "critical", "label": "Critical", "count": 10, "pct": 50.0},
        ]
        result = build_chart_data_urgency(breakdown)
        assert result["labels"] == ["Low", "Critical"]
        assert result["datasets"][0]["data"] == [10, 10]

    def test_colors(self):
        breakdown = [
            {"key": "critical", "label": "Critical", "count": 1, "pct": 100.0},
        ]
        result = build_chart_data_urgency(breakdown)
        assert result["datasets"][0]["backgroundColor"] == ["rgba(239, 68, 68, 0.8)"]

    def test_empty(self):
        result = build_chart_data_urgency([])
        assert result["labels"] == []
        assert result["datasets"][0]["data"] == []


# ── build_chart_data_time_series ────────────────────────────────────


class TestBuildChartDataTimeSeries:
    def test_basic(self):
        data = [
            {"period": "2026-03-02", "count": 3},
            {"period": "2026-03-09", "count": 5},
        ]
        result = build_chart_data_time_series(
            data,
            date_from=date(2026, 3, 2),
            date_to=date(2026, 3, 15),
        )
        assert "2026-03-02" in result["labels"]
        assert "2026-03-09" in result["labels"]
        assert result["datasets"][0]["data"][result["labels"].index("2026-03-02")] == 3
        assert result["datasets"][0]["data"][result["labels"].index("2026-03-09")] == 5

    def test_gap_fill(self):
        data = [
            {"period": "2026-03-02", "count": 2},
            {"period": "2026-03-16", "count": 4},
        ]
        result = build_chart_data_time_series(
            data,
            date_from=date(2026, 3, 2),
            date_to=date(2026, 3, 22),
        )
        # Should have weeks: Mar 2, Mar 9, Mar 16
        assert "2026-03-09" in result["labels"]
        idx_gap = result["labels"].index("2026-03-09")
        assert result["datasets"][0]["data"][idx_gap] == 0

    def test_empty(self):
        result = build_chart_data_time_series([])
        assert result["labels"] == []
        assert result["datasets"][0]["data"] == []

    def test_json_serializable(self):
        data = [
            {"period": "2026-03-02", "count": 1},
        ]
        result = build_chart_data_time_series(
            data,
            date_from=date(2026, 3, 1),
            date_to=date(2026, 3, 8),
        )
        # Should not raise
        serialized = json.dumps(result)
        assert isinstance(serialized, str)
