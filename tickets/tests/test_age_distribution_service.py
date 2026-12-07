"""Pure unit tests for age-distribution service functions."""

from __future__ import annotations

from tickets.services.reporting import (
    _AGE_BUCKETS,
    build_age_distribution_breakdown,
    build_chart_data_age_distribution,
)


def test_breakdown_empty_input_returns_six_zero_entries():
    counts = {k: 0 for k, _, _ in _AGE_BUCKETS}
    out = build_age_distribution_breakdown(counts)
    assert len(out) == 6
    assert all(b["count"] == 0 for b in out)
    assert all(b["pct"] == 0.0 for b in out)
    keys = [b["key"] for b in out]
    assert keys == ["0_1d", "1_3d", "3_7d", "7_14d", "14_30d", "30d_plus"]


def test_breakdown_all_buckets_populated_pct_sums_to_100():
    counts = {"0_1d": 1, "1_3d": 2, "3_7d": 3, "7_14d": 4, "14_30d": 5, "30d_plus": 5}
    out = build_age_distribution_breakdown(counts)
    assert sum(b["count"] for b in out) == 20
    # Percentages round-trip: 5/20 = 25.0, 4/20 = 20.0, etc.
    pct_sum = sum(b["pct"] for b in out)
    assert 99.5 <= pct_sum <= 100.5
    # Labels in order
    labels = [b["label"] for b in out]
    assert labels == ["< 1 day", "1–3 days", "3–7 days", "7–14 days", "14–30 days", "30+ days"]


def test_breakdown_handles_missing_bucket_keys_safely():
    """Input dict missing some buckets — those default to 0, no KeyError."""
    counts = {"0_1d": 5}  # only one bucket present
    out = build_age_distribution_breakdown(counts)
    assert len(out) == 6
    assert out[0]["count"] == 5
    for entry in out[1:]:
        assert entry["count"] == 0


def test_chart_data_uses_color_grading_in_order():
    """build_chart_data_age_distribution emits backgroundColor list matching _AGE_BUCKETS order."""
    breakdown = build_age_distribution_breakdown({k: 1 for k, _, _ in _AGE_BUCKETS})
    chart = build_chart_data_age_distribution(breakdown)
    expected_bg = [color for _, _, color in _AGE_BUCKETS]
    assert chart["datasets"][0]["backgroundColor"] == expected_bg
    # Border colors are the same rgb but with alpha=1
    expected_border = [color.replace(", 0.8)", ", 1)") for _, _, color in _AGE_BUCKETS]
    assert chart["datasets"][0]["borderColor"] == expected_border
