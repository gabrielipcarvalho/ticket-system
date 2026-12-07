"""SLA threshold definitions. Pure constants — no Django imports."""

from __future__ import annotations

from datetime import timedelta
from enum import Enum


class SlaStatus(str, Enum):
    ON_TRACK = "on_track"
    AT_RISK = "at_risk"
    BREACHED = "breached"
    MET = "met"
    NOT_APPLICABLE = "not_applicable"


# Urgency -> (first_response_limit, resolution_limit)
SLA_THRESHOLDS: dict[str, tuple[timedelta, timedelta]] = {
    "critical": (timedelta(hours=1), timedelta(hours=8)),
    "high": (timedelta(hours=4), timedelta(hours=24)),
    "medium": (timedelta(hours=12), timedelta(hours=48)),
    "low": (timedelta(hours=24), timedelta(hours=72)),
}

AT_RISK_THRESHOLD = 0.80  # At-risk when >= 80% of limit elapsed
