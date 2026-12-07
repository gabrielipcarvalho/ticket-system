"""
Pure service: build reporting data structures for the dashboard.

No I/O. No database. No Django ORM. ZERO Django imports.
Imports ONLY from tickets/constants/.
"""

from __future__ import annotations

from datetime import date, timedelta

from tickets.constants.categories import CATEGORY_TREE
from tickets.constants.sla import SlaStatus
from tickets.constants.status import TicketStatus
from tickets.constants.urgency import Urgency


def format_duration(seconds: float | None) -> str:
    """
    Format seconds as a human-readable duration string.

    Examples: "2h 30m", "1d 4h", "45m", "N/A"
    """
    if seconds is None:
        return "N/A"

    total = int(seconds)
    if total < 0:
        return "0m"

    days = total // 86400
    hours = (total % 86400) // 3600
    minutes = (total % 3600) // 60

    if days > 0:
        if hours > 0:
            return "%dd %dh" % (days, hours)
        return "%dd" % days
    if hours > 0:
        if minutes > 0:
            return "%dh %dm" % (hours, minutes)
        return "%dh" % hours
    if minutes > 0:
        return "%dm" % minutes
    return "< 1m"


def compute_sla_compliance_from_statuses(
    *,
    first_response_statuses: list[SlaStatus],
    resolution_statuses: list[SlaStatus],
) -> dict:
    """
    Compute SLA compliance percentages from pre-computed SlaStatus values.

    Takes lists of SlaStatus enum values (already computed by the view via
    sla.compute_first_response_sla / compute_resolution_sla per ticket).

    Returns dict with:
      - first_response_met: int (count)
      - first_response_breached: int (count)
      - first_response_total: int
      - first_response_pct: float (0-100)
      - resolution_met: int (count)
      - resolution_breached: int (count)
      - resolution_total: int
      - resolution_pct: float (0-100)
      - overall_pct: float (0-100, combined)
    """
    # First response: count MET vs BREACHED (ignore NOT_APPLICABLE, ON_TRACK, AT_RISK)
    fr_met = sum(1 for s in first_response_statuses if s == SlaStatus.MET)
    fr_breached = sum(1 for s in first_response_statuses if s == SlaStatus.BREACHED)
    fr_total = fr_met + fr_breached
    fr_pct = (fr_met / fr_total * 100) if fr_total > 0 else 0.0

    # Resolution: count MET vs BREACHED
    res_met = sum(1 for s in resolution_statuses if s == SlaStatus.MET)
    res_breached = sum(1 for s in resolution_statuses if s == SlaStatus.BREACHED)
    res_total = res_met + res_breached
    res_pct = (res_met / res_total * 100) if res_total > 0 else 0.0

    # Overall: combined MET / (MET + BREACHED) across both
    combined_met = fr_met + res_met
    combined_total = fr_total + res_total
    overall_pct = (combined_met / combined_total * 100) if combined_total > 0 else 0.0

    return {
        "first_response_met": fr_met,
        "first_response_breached": fr_breached,
        "first_response_total": fr_total,
        "first_response_pct": round(fr_pct, 1),
        "resolution_met": res_met,
        "resolution_breached": res_breached,
        "resolution_total": res_total,
        "resolution_pct": round(res_pct, 1),
        "overall_pct": round(overall_pct, 1),
    }


def build_summary_cards(
    *,
    status_counts: dict[str, int],
    sla_compliance: dict,
    resolution_stats: dict,
) -> list[dict]:
    """
    Build the 4 summary cards for the dashboard header.

    Returns list of dicts with: title, value, subtitle, color.
    """
    total = sum(status_counts.values())
    open_statuses = {
        TicketStatus.NEW.value,
        TicketStatus.TRIAGED.value,
        TicketStatus.IN_PROGRESS.value,
    }
    open_count = sum(status_counts.get(s, 0) for s in open_statuses)

    sla_pct = sla_compliance.get("overall_pct", 0.0)
    avg_resolution = format_duration(resolution_stats.get("avg_seconds"))

    return [
        {
            "title": "Total Tickets",
            "value": str(total),
            "subtitle": "in selected period",
            "color": "violet",
        },
        {
            "title": "Open Tickets",
            "value": str(open_count),
            "subtitle": "new + reviewed + in progress",
            "color": "blue",
        },
        {
            "title": "SLA Compliance",
            "value": "%.1f%%" % sla_pct,
            "subtitle": "met / (met + breached)",
            "color": "emerald" if sla_pct >= 80 else "amber" if sla_pct >= 60 else "red",
        },
        {
            "title": "Avg Resolution",
            "value": avg_resolution,
            "subtitle": "%d resolved tickets" % resolution_stats.get("count", 0),
            "color": "cyan",
        },
    ]


def build_status_breakdown(status_counts: dict[str, int]) -> list[dict]:
    """
    Build ordered status breakdown with labels and percentages.

    Returns list of dicts with: key, label, count, pct.
    Ordered by TicketStatus definition order.
    """
    total = sum(status_counts.values())
    result = []
    for choice_value, choice_label in TicketStatus.choices:
        count = status_counts.get(choice_value, 0)
        pct = (count / total * 100) if total > 0 else 0.0
        result.append({
            "key": choice_value,
            "label": choice_label,
            "count": count,
            "pct": round(pct, 1),
        })
    return result


def build_urgency_breakdown(urgency_counts: dict[str, int]) -> list[dict]:
    """
    Build ordered urgency breakdown with labels and percentages.

    Returns list of dicts with: key, label, count, pct.
    Ordered by Urgency definition order.
    """
    total = sum(urgency_counts.values())
    result = []
    for choice_value, choice_label in Urgency.choices:
        if choice_value == "unset":
            continue
        count = urgency_counts.get(choice_value, 0)
        pct = (count / total * 100) if total > 0 else 0.0
        result.append({
            "key": choice_value,
            "label": choice_label,
            "count": count,
            "pct": round(pct, 1),
        })
    return result


def build_category_breakdown(category_counts: dict[str, int]) -> list[dict]:
    """
    Build category breakdown using CATEGORY_TREE labels.

    Returns list of dicts with: key, label, count, pct.
    Ordered by count descending. Skips categories with 0 tickets.
    """
    total = sum(category_counts.values())
    result = []
    for cat_key, count in category_counts.items():
        cat_data = CATEGORY_TREE.get(cat_key)
        label = cat_data["label"] if cat_data else cat_key
        pct = (count / total * 100) if total > 0 else 0.0
        result.append({
            "key": cat_key,
            "label": label,
            "count": count,
            "pct": round(pct, 1),
        })
    # Sort by count descending
    result.sort(key=lambda r: r["count"], reverse=True)
    return result


def build_organization_breakdown(org_counts: list[dict]) -> list[dict]:
    """
    Build organization breakdown with percentages.

    Receives list of dicts with organization_name, count from the repo.
    Returns list of dicts with: label, count, pct (same shape as other breakdowns).
    """
    total = sum(row["count"] for row in org_counts)
    return [
        {
            "label": row["organization_name"],
            "count": row["count"],
            "pct": round(row["count"] / total * 100, 1) if total > 0 else 0.0,
        }
        for row in org_counts
    ]


# ── Chart data builders ─────────────────────────────────────────────

_STATUS_COLORS = {
    "new": "rgba(139, 92, 246, 0.8)",
    "triaged": "rgba(59, 130, 246, 0.8)",
    "in_progress": "rgba(34, 211, 238, 0.8)",
    "resolved": "rgba(52, 211, 153, 0.8)",
}

_URGENCY_COLORS = {
    "low": "rgba(52, 211, 153, 0.8)",
    "medium": "rgba(251, 191, 36, 0.8)",
    "high": "rgba(249, 115, 22, 0.8)",
    "critical": "rgba(239, 68, 68, 0.8)",
}

_FALLBACK_COLOR = "rgba(107, 114, 128, 0.8)"


def build_chart_data_status(status_breakdown: list[dict]) -> dict:
    """Chart.js-compatible dict for status doughnut chart."""
    labels = [r["label"] for r in status_breakdown]
    data = [r["count"] for r in status_breakdown]
    colors = [
        _STATUS_COLORS.get(r["key"], _FALLBACK_COLOR) for r in status_breakdown
    ]
    return {"labels": labels, "datasets": [{"data": data, "backgroundColor": colors}]}


def build_chart_data_urgency(urgency_breakdown: list[dict]) -> dict:
    """Chart.js-compatible dict for urgency doughnut chart."""
    labels = [r["label"] for r in urgency_breakdown]
    data = [r["count"] for r in urgency_breakdown]
    colors = [
        _URGENCY_COLORS.get(r["key"], _FALLBACK_COLOR) for r in urgency_breakdown
    ]
    return {"labels": labels, "datasets": [{"data": data, "backgroundColor": colors}]}


def _monday_on_or_before(d: date) -> date:
    """Return the Monday on or before the given date."""
    return d - timedelta(days=d.weekday())


_AGE_BUCKETS: list[tuple[str, str, str]] = [
    ("0_1d",     "< 1 day",    "rgba(52, 211, 153, 0.8)"),
    ("1_3d",     "1–3 days",   "rgba(132, 204, 22, 0.8)"),
    ("3_7d",     "3–7 days",   "rgba(251, 191, 36, 0.8)"),
    ("7_14d",    "7–14 days",  "rgba(251, 146, 60, 0.8)"),
    ("14_30d",   "14–30 days", "rgba(248, 113, 113, 0.8)"),
    ("30d_plus", "30+ days",   "rgba(239, 68, 68, 0.8)"),
]


def build_age_distribution_breakdown(counts: dict[str, int]) -> list[dict]:
    """Return ordered list of dicts with key, label, count, pct for the Open Ticket Age chart.

    Order is fixed by `_AGE_BUCKETS` regardless of input dict iteration order.
    """
    total = sum(counts.values())
    out = []
    for key, label, _color in _AGE_BUCKETS:
        c = counts.get(key, 0)
        pct = (c / total * 100.0) if total > 0 else 0.0
        out.append({"key": key, "label": label, "count": c, "pct": round(pct, 1)})
    return out


def _opaque(rgba: str) -> str:
    """rgba(r, g, b, a) -> rgba(r, g, b, 1) — robust to any alpha string."""
    prefix, _alpha = rgba.rsplit(",", 1)
    return f"{prefix}, 1)"


def build_chart_data_age_distribution(breakdown: list[dict]) -> dict:
    """Chart.js-compatible dict: bar chart with per-bucket green-to-red color grading."""
    labels = [b["label"] for b in breakdown]
    data = [b["count"] for b in breakdown]
    bg = [color for _, _, color in _AGE_BUCKETS]
    border = [_opaque(color) for _, _, color in _AGE_BUCKETS]
    return {
        "labels": labels,
        "datasets": [{
            "data": data,
            "backgroundColor": bg,
            "borderColor": border,
            "borderWidth": 1,
            "borderRadius": 6,
        }],
    }


# Retained for re-use; the dashboard now shows the Open Ticket Age Distribution chart instead.
def build_chart_data_time_series(
    time_series: list[dict],
    *,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    """
    Chart.js-compatible dict for tickets-over-time bar chart.

    Gap-fills missing weeks between date_from and date_to so every week
    appears on the x-axis even if it has zero tickets.

    Parameters date_from / date_to can be date or datetime objects
    (only the .date() portion is used when they have it).
    """
    if not time_series and (date_from is None or date_to is None):
        return {"labels": [], "datasets": [{"data": [], "backgroundColor": "rgba(139, 92, 246, 0.7)", "borderColor": "rgba(139, 92, 246, 1)", "borderWidth": 1, "borderRadius": 6}]}

    # Build lookup from repo data: "YYYY-MM-DD" -> count
    lookup: dict[str, int] = {r["period"]: r["count"] for r in time_series}

    # Resolve date boundaries
    if date_from is not None:
        start = date_from.date() if hasattr(date_from, "date") else date_from
    elif time_series:
        start = date.fromisoformat(time_series[0]["period"])
    else:
        start = date.today()

    if date_to is not None:
        end = date_to.date() if hasattr(date_to, "date") else date_to
    elif time_series:
        start_last = date.fromisoformat(time_series[-1]["period"])
        end = start_last
    else:
        end = date.today()

    # Align to Mondays
    current = _monday_on_or_before(start)
    end_monday = _monday_on_or_before(end)

    labels: list[str] = []
    data: list[int] = []

    while current <= end_monday:
        key = current.strftime("%Y-%m-%d")
        labels.append(key)
        data.append(lookup.get(key, 0))
        current += timedelta(weeks=1)

    # If no buckets were produced (date_from == date_to on same week), ensure at least one
    if not labels and date_from is not None:
        key = _monday_on_or_before(
            date_from.date() if hasattr(date_from, "date") else date_from
        ).strftime("%Y-%m-%d")
        labels.append(key)
        data.append(lookup.get(key, 0))

    return {
        "labels": labels,
        "datasets": [{
            "data": data,
            "backgroundColor": "rgba(139, 92, 246, 0.7)",
            "borderColor": "rgba(139, 92, 246, 1)",
            "borderWidth": 1,
            "borderRadius": 6,
        }],
    }


_SERVICE_LINE_SHORT = {
    "product": "Product",
    "it_general": "General IT",
}

_SERVICE_LINE_COLORS = {
    "product": "rgba(139, 92, 246, 0.8)",
    "it_general": "rgba(6, 182, 212, 0.8)",
}


def build_service_line_breakdown(service_line_counts: dict[str, int]) -> list[dict]:
    """Build ordered service line breakdown with labels and percentages."""
    total = sum(service_line_counts.values())
    result = []
    for key, count in service_line_counts.items():
        pct = (count / total * 100) if total > 0 else 0.0
        result.append({
            "key": key,
            "label": _SERVICE_LINE_SHORT.get(key, key),
            "count": count,
            "pct": round(pct, 1),
        })
    return result


def build_chart_data_service_line(service_line_breakdown: list[dict]) -> dict:
    """Chart.js-compatible dict for service line doughnut chart."""
    labels = [r["label"] for r in service_line_breakdown]
    data = [r["count"] for r in service_line_breakdown]
    colors = [
        _SERVICE_LINE_COLORS.get(r["key"], _FALLBACK_COLOR) for r in service_line_breakdown
    ]
    return {"labels": labels, "datasets": [{"data": data, "backgroundColor": colors}]}

