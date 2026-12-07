"""
Pure service: compute SLA status for tickets.

No I/O. No database. No Django ORM. Deterministic.
The `now` parameter is always explicit — no calls to timezone.now().
"""

from __future__ import annotations

from datetime import datetime, timedelta

from tickets.constants.sla import AT_RISK_THRESHOLD, SLA_THRESHOLDS, SlaStatus


def compute_first_response_sla(
    *,
    urgency: str,
    created_at: datetime,
    triaged_at: datetime | None,
    now: datetime,
) -> SlaStatus:
    """
    Compute the first-response SLA status.

    First response = triaged_at (triage is the first response action).
    If urgency is not in thresholds, returns NOT_APPLICABLE.
    """
    thresholds = SLA_THRESHOLDS.get(urgency)
    if thresholds is None:
        return SlaStatus.NOT_APPLICABLE

    limit = thresholds[0]

    if triaged_at is not None:
        elapsed = triaged_at - created_at
        if elapsed <= limit:
            return SlaStatus.MET
        return SlaStatus.BREACHED

    # Not yet triaged — check current elapsed time
    elapsed = now - created_at
    if elapsed >= limit:
        return SlaStatus.BREACHED
    if elapsed >= limit * AT_RISK_THRESHOLD:
        return SlaStatus.AT_RISK
    return SlaStatus.ON_TRACK


def compute_resolution_sla(
    *,
    urgency: str,
    created_at: datetime,
    resolved_at: datetime | None,
    status: str,
    now: datetime,
) -> SlaStatus:
    """
    Compute the resolution SLA status.

    Resolution = time from creation to resolved status.
    If urgency is not in thresholds, returns NOT_APPLICABLE.
    """
    thresholds = SLA_THRESHOLDS.get(urgency)
    if thresholds is None:
        return SlaStatus.NOT_APPLICABLE

    limit = thresholds[1]

    if resolved_at is not None:
        elapsed = resolved_at - created_at
        if elapsed <= limit:
            return SlaStatus.MET
        return SlaStatus.BREACHED

    # Not yet resolved — check current elapsed time
    elapsed = now - created_at
    if elapsed >= limit:
        return SlaStatus.BREACHED
    if elapsed >= limit * AT_RISK_THRESHOLD:
        return SlaStatus.AT_RISK
    return SlaStatus.ON_TRACK


def compute_sla_summary(
    *,
    urgency: str,
    created_at: datetime,
    triaged_at: datetime | None,
    resolved_at: datetime | None,
    status: str,
    now: datetime,
) -> dict:
    """
    Compute a full SLA summary for a ticket.

    Returns a dict with:
      - first_response: SlaStatus
      - resolution: SlaStatus
      - overall: SlaStatus (worst of the two)
      - first_response_limit: timedelta | None
      - resolution_limit: timedelta | None
      - first_response_elapsed: timedelta
      - resolution_elapsed: timedelta
    """
    thresholds = SLA_THRESHOLDS.get(urgency)
    first_response_limit = thresholds[0] if thresholds else None
    resolution_limit = thresholds[1] if thresholds else None

    # Legacy data: non-NEW ticket with null triaged_at
    # (ticket was triaged before triaged_at tracking existed)
    if status != "new" and triaged_at is None:
        first_response = SlaStatus.NOT_APPLICABLE
    else:
        first_response = compute_first_response_sla(
            urgency=urgency,
            created_at=created_at,
            triaged_at=triaged_at,
            now=now,
        )

    resolution = compute_resolution_sla(
        urgency=urgency,
        created_at=created_at,
        resolved_at=resolved_at,
        status=status,
        now=now,
    )

    overall = _worst_status(first_response, resolution)

    first_response_elapsed = (triaged_at or now) - created_at
    resolution_elapsed = (resolved_at or now) - created_at

    return {
        "first_response": first_response,
        "resolution": resolution,
        "overall": overall,
        "first_response_limit": first_response_limit,
        "resolution_limit": resolution_limit,
        "first_response_elapsed": first_response_elapsed,
        "resolution_elapsed": resolution_elapsed,
    }


# Severity ranking for picking the "worst" status
_STATUS_SEVERITY: dict[SlaStatus, int] = {
    SlaStatus.NOT_APPLICABLE: 0,
    SlaStatus.MET: 1,
    SlaStatus.ON_TRACK: 2,
    SlaStatus.AT_RISK: 3,
    SlaStatus.BREACHED: 4,
}


def _worst_status(a: SlaStatus, b: SlaStatus) -> SlaStatus:
    """Return the more severe of two SLA statuses."""
    if _STATUS_SEVERITY[a] >= _STATUS_SEVERITY[b]:
        return a
    return b
