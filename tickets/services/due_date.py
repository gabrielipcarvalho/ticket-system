"""
Pure due date and card aging service — zero Django imports.

Computes due date status and staleness level from datetime inputs.
"""

from __future__ import annotations

import enum
from datetime import datetime


class DueDateStatus(str, enum.Enum):
    OVERDUE = "overdue"
    APPROACHING = "approaching"
    ON_TIME = "on_time"
    NONE = "none"
    MET = "met"


def compute_due_date_status(
    *,
    due_date: datetime | None,
    resolved_at: datetime | None,
    status: str,
    now: datetime,
) -> str:
    """Pure computation of due date status. Returns string value, not enum."""
    if due_date is None:
        return DueDateStatus.NONE.value
    if status == "resolved":
        if resolved_at and resolved_at <= due_date:
            return DueDateStatus.MET.value
        return DueDateStatus.OVERDUE.value
    if now > due_date:
        return DueDateStatus.OVERDUE.value
    if (due_date - now).total_seconds() < 86400:
        return DueDateStatus.APPROACHING.value
    return DueDateStatus.ON_TIME.value


def compute_staleness_level(
    *,
    last_activity: datetime | None,
    status: str,
    now: datetime,
) -> str:
    """Return staleness level based on time since last activity.

    Returns: "fresh" (<24h), "aging" (1-3 days), "stale" (3-7 days), "dormant" (>7 days).
    Resolved tickets are always "fresh" (no staleness indicator).
    """
    if status == "resolved" or last_activity is None:
        return "fresh"
    age = now - last_activity
    if age.days < 1:
        return "fresh"
    if age.days < 3:
        return "aging"
    if age.days < 7:
        return "stale"
    return "dormant"
