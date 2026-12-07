"""
Reporting repository -- aggregation queries for the dashboard.

Documented exception: returns plain dicts (not Pydantic DTOs) because
aggregation results don't map to domain entities. This is the ONLY repo
that does so.
"""

from __future__ import annotations

import logging
from datetime import datetime
from uuid import UUID

from django.db import models
from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Max, Min, Subquery
from django.db.models.functions import TruncWeek

from accounts.constants.roles import STAFF_ROLES
from tickets.models import Comment, Ticket

logger = logging.getLogger(__name__)


def _base_qs(
    *,
    organization_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
):
    """Shared queryset filter for date range and optional org scoping."""
    qs = Ticket.objects.all()
    if organization_id is not None:
        qs = qs.filter(organization_id=organization_id)
    if date_from is not None:
        qs = qs.filter(created_at__gte=date_from)
    if date_to is not None:
        qs = qs.filter(created_at__lte=date_to)
    return qs


def get_ticket_counts_by_status(
    *,
    organization_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> dict[str, int]:
    """Return {status_value: count} for tickets matching filters."""
    qs = _base_qs(
        organization_id=organization_id, date_from=date_from, date_to=date_to
    )
    rows = qs.values("status").annotate(count=Count("id")).order_by("status")
    return {row["status"]: row["count"] for row in rows}


def get_ticket_counts_by_urgency(
    *,
    organization_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> dict[str, int]:
    """Return {urgency_value: count} for tickets matching filters."""
    qs = _base_qs(
        organization_id=organization_id, date_from=date_from, date_to=date_to
    )
    rows = qs.values("urgency").annotate(count=Count("id")).order_by("urgency")
    return {row["urgency"]: row["count"] for row in rows}


def get_ticket_counts_by_category(
    *,
    organization_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> dict[str, int]:
    """Return {category_value: count} for tickets matching filters."""
    qs = _base_qs(
        organization_id=organization_id, date_from=date_from, date_to=date_to
    )
    rows = qs.values("category").annotate(count=Count("id")).order_by("category")
    return {row["category"]: row["count"] for row in rows}


def get_ticket_counts_by_service_line(
    *,
    organization_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> dict[str, int]:
    """Return {service_line_value: count} for tickets matching filters."""
    qs = _base_qs(
        organization_id=organization_id, date_from=date_from, date_to=date_to
    )
    qs = qs.exclude(service_line="")
    rows = qs.values("service_line").annotate(count=Count("id")).order_by("service_line")
    return {row["service_line"]: row["count"] for row in rows}


def get_resolution_time_stats(
    *,
    organization_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> dict:
    """
    Return resolution time statistics for resolved tickets.

    Returns dict with avg_seconds, min_seconds, max_seconds, count.
    Only includes tickets that have a resolved_at timestamp.
    """
    qs = _base_qs(
        organization_id=organization_id, date_from=date_from, date_to=date_to
    )
    qs = qs.filter(resolved_at__isnull=False)

    duration_expr = ExpressionWrapper(
        F("resolved_at") - F("created_at"),
        output_field=DurationField(),
    )
    qs = qs.annotate(resolution_duration=duration_expr)

    stats = qs.aggregate(
        avg_duration=Avg("resolution_duration"),
        min_duration=Min("resolution_duration"),
        max_duration=Max("resolution_duration"),
        count=Count("id"),
    )

    return {
        "avg_seconds": stats["avg_duration"].total_seconds() if stats["avg_duration"] else None,
        "min_seconds": stats["min_duration"].total_seconds() if stats["min_duration"] else None,
        "max_seconds": stats["max_duration"].total_seconds() if stats["max_duration"] else None,
        "count": stats["count"],
    }


def get_tickets_for_sla_stats(
    *,
    organization_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> list[dict]:
    """
    Return ticket data needed for SLA computation in the view.

    Returns list of dicts with urgency, created_at, triaged_at, resolved_at, status.
    """
    qs = _base_qs(
        organization_id=organization_id, date_from=date_from, date_to=date_to
    )
    return list(
        qs.values("urgency", "created_at", "triaged_at", "resolved_at", "status")
    )


def get_ticket_counts_by_organization(
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> list[dict]:
    """
    Return ticket counts grouped by organization.

    Returns list of dicts with organization_name and count, ordered by count desc.
    """
    qs = Ticket.objects.all()
    if date_from is not None:
        qs = qs.filter(created_at__gte=date_from)
    if date_to is not None:
        qs = qs.filter(created_at__lte=date_to)

    rows = (
        qs.values(organization_name=F("organization__name"))
        .annotate(count=Count("id"))
        .order_by("-count")
    )
    return [
        {
            "organization_name": row["organization_name"] or "No Organization",
            "count": row["count"],
        }
        for row in rows
    ]


# Retained for re-use; the dashboard now shows the Open Ticket Age Distribution chart instead.
def get_tickets_over_time(
    *,
    organization_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> list[dict]:
    """Return ticket counts grouped by week. list[dict] with period + count."""
    qs = _base_qs(
        organization_id=organization_id, date_from=date_from, date_to=date_to
    )
    rows = (
        qs.annotate(week=TruncWeek("created_at"))
        .values("week")
        .annotate(count=Count("id"))
        .order_by("week")
    )
    return [
        {"period": r["week"].strftime("%Y-%m-%d"), "count": r["count"]}
        for r in rows
    ]


def get_open_ticket_age_distribution(
    *,
    organization_id: UUID | None = None,
    now: datetime,
) -> dict[str, int]:
    """Return {bucket_key: count} for currently-open tickets bucketed by days-open.

    Bucket keys: '0_1d', '1_3d', '3_7d', '7_14d', '14_30d', '30d_plus'.
    Open = status != 'resolved' (cancelled tickets are status=resolved with
    resolution_type=cancelled, so they are correctly excluded).
    `now` is required for determinism (mirrors sla.py's pattern).
    """
    qs = Ticket.objects.exclude(status="resolved")
    if organization_id is not None:
        qs = qs.filter(organization_id=organization_id)

    counts = {"0_1d": 0, "1_3d": 0, "3_7d": 0, "7_14d": 0, "14_30d": 0, "30d_plus": 0}
    for created_at in qs.values_list("created_at", flat=True):
        days = (now - created_at).total_seconds() / 86400.0
        if days < 1:
            counts["0_1d"] += 1
        elif days < 3:
            counts["1_3d"] += 1
        elif days < 7:
            counts["3_7d"] += 1
        elif days < 14:
            counts["7_14d"] += 1
        elif days < 30:
            counts["14_30d"] += 1
        else:
            counts["30d_plus"] += 1
    return counts


def get_avg_first_staff_response_time(
    *,
    organization_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> dict:
    """
    Compute average time from ticket creation to first public comment by a staff user.

    Returns dict with avg_seconds and count.
    """
    qs = _base_qs(
        organization_id=organization_id, date_from=date_from, date_to=date_to
    )
    staff_role_values = [r.value for r in STAFF_ROLES]

    # Subquery: first staff public comment created_at per ticket
    first_staff_comment = (
        Comment.objects.filter(
            ticket_id=models.OuterRef("pk"),
            author__role__in=staff_role_values,
        )
        .exclude(comment_type="internal")
        .exclude(comment_type="stacktrace")
        .order_by("created_at")
        .values("created_at")[:1]
    )

    qs = qs.annotate(
        first_staff_comment_at=Subquery(first_staff_comment),
    ).filter(
        first_staff_comment_at__isnull=False,
    ).annotate(
        response_duration=ExpressionWrapper(
            F("first_staff_comment_at") - F("created_at"),
            output_field=DurationField(),
        ),
    )

    stats = qs.aggregate(
        avg_duration=Avg("response_duration"),
        count=Count("id"),
    )

    return {
        "avg_seconds": stats["avg_duration"].total_seconds() if stats["avg_duration"] else None,
        "count": stats["count"],
    }


def get_avg_comments_per_ticket(
    *,
    organization_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> dict:
    """
    Compute average number of (non-internal) comments per ticket.

    Returns dict with avg_comments and ticket_count.
    """
    qs = _base_qs(
        organization_id=organization_id, date_from=date_from, date_to=date_to
    )
    qs = qs.annotate(
        comment_count=Count(
            "comments",
            filter=~models.Q(comments__comment_type="internal") & ~models.Q(comments__comment_type="stacktrace"),
        )
    )

    stats = qs.aggregate(
        avg_comments=Avg("comment_count"),
        ticket_count=Count("id"),
    )

    return {
        "avg_comments": round(stats["avg_comments"], 1) if stats["avg_comments"] else 0.0,
        "ticket_count": stats["ticket_count"],
    }


def get_tickets_for_csv_export(
    *,
    organization_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
):
    """
    Return an iterator of ticket dicts for CSV export.

    Uses .values().iterator() for memory efficiency on large datasets.
    """
    qs = _base_qs(
        organization_id=organization_id, date_from=date_from, date_to=date_to
    )
    return qs.annotate(
        org_name=F("organization__name"),
        requester_email_val=F("requester__email"),
        requester_first=F("requester__first_name"),
        requester_last=F("requester__last_name"),
        assignee_email_val=F("assignee__email"),
        assignee_first=F("assignee__first_name"),
        assignee_last=F("assignee__last_name"),
        comment_count=Count(
            "comments",
            filter=~models.Q(comments__comment_type="internal") & ~models.Q(comments__comment_type="stacktrace"),
        ),
        last_comment_at=Max(
            "comments__created_at",
            filter=~models.Q(comments__comment_type="internal") & ~models.Q(comments__comment_type="stacktrace"),
        ),
    ).values(
        "reference_number",
        "title",
        "status",
        "urgency",
        "category",
        "subcategory",
        "pathway",
        "service_line",
        "org_name",
        "requester_email_val",
        "requester_first",
        "requester_last",
        "assignee_email_val",
        "assignee_first",
        "assignee_last",
        "opened_on_behalf",
        "resolution_type",
        "created_at",
        "triaged_at",
        "started_at",
        "resolved_at",
        "comment_count",
        "last_comment_at",
    ).order_by("-created_at").iterator()
