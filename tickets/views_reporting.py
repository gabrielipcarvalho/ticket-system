"""
Reporting views -- staff dashboard, org-admin dashboard, CSV export.

Separated from views.py to keep file sizes manageable.
"""

import csv
import io
import logging
from datetime import datetime, timedelta
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden, StreamingHttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET

from accounts.constants.roles import STAFF_ROLES
from tickets.repos import organizations_repo, reporting_repo
from tickets.services import reporting as reporting_service
from tickets.services.sla import compute_first_response_sla, compute_resolution_sla

logger = logging.getLogger(__name__)


def _parse_date_filters(request):
    """
    Parse date_from/date_to from GET params. Default to last 30 days.

    Returns (date_from, date_to, date_from_str, date_to_str).
    date_from/date_to are timezone-aware datetimes.
    date_from_str/date_to_str are YYYY-MM-DD strings for the form inputs.
    """
    now = timezone.now()
    default_from = now - timedelta(days=30)

    date_from_str = request.GET.get("date_from", "").strip()
    date_to_str = request.GET.get("date_to", "").strip()

    if date_from_str:
        try:
            naive = datetime.strptime(date_from_str, "%Y-%m-%d")
            date_from = timezone.make_aware(naive)
        except ValueError:
            date_from = default_from
            date_from_str = default_from.strftime("%Y-%m-%d")
    else:
        date_from = default_from
        date_from_str = default_from.strftime("%Y-%m-%d")

    if date_to_str:
        try:
            naive = datetime.strptime(date_to_str, "%Y-%m-%d")
            # End of day
            date_to = timezone.make_aware(naive.replace(hour=23, minute=59, second=59))
        except ValueError:
            date_to = now
            date_to_str = now.strftime("%Y-%m-%d")
    else:
        date_to = now
        date_to_str = now.strftime("%Y-%m-%d")

    return date_from, date_to, date_from_str, date_to_str


def _compute_sla_for_tickets(sla_ticket_data, now):
    """
    Compute SLA statuses for a list of ticket dicts from the repo.

    Returns (first_response_statuses, resolution_statuses) as lists of SlaStatus.
    """
    first_response_statuses = []
    resolution_statuses = []

    for t in sla_ticket_data:
        fr_status = compute_first_response_sla(
            urgency=t["urgency"],
            created_at=t["created_at"],
            triaged_at=t["triaged_at"],
            now=now,
        )
        res_status = compute_resolution_sla(
            urgency=t["urgency"],
            created_at=t["created_at"],
            resolved_at=t["resolved_at"],
            status=t["status"],
            now=now,
        )
        first_response_statuses.append(fr_status)
        resolution_statuses.append(res_status)

    return first_response_statuses, resolution_statuses


def _build_csv_export_url(request, organization_id=None):
    """Build CSV export URL preserving current date filters."""
    params = []
    date_from = request.GET.get("date_from", "")
    date_to = request.GET.get("date_to", "")
    if date_from:
        params.append("date_from=%s" % date_from)
    if date_to:
        params.append("date_to=%s" % date_to)
    if organization_id:
        params.append("org=%s" % organization_id)
    elif request.GET.get("org"):
        params.append("org=%s" % request.GET["org"])
    qs = "&".join(params)
    base = reverse("dashboard_csv_export")
    return "%s?%s" % (base, qs) if qs else base


@login_required
@require_GET
def staff_dashboard_view(request):
    """Staff-only dashboard with reporting stats."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()

    date_from, date_to, date_from_str, date_to_str = _parse_date_filters(request)

    # Optional org filter for staff
    org_filter_id = None
    org_filter_str = request.GET.get("org", "").strip()
    if org_filter_str:
        try:
            org_filter_id = UUID(org_filter_str)
        except ValueError:
            org_filter_id = None

    filter_kwargs = {
        "organization_id": org_filter_id,
        "date_from": date_from,
        "date_to": date_to,
    }

    # Fetch aggregated data from reporting repo
    status_counts = reporting_repo.get_ticket_counts_by_status(**filter_kwargs)
    urgency_counts = reporting_repo.get_ticket_counts_by_urgency(**filter_kwargs)
    category_counts = reporting_repo.get_ticket_counts_by_category(**filter_kwargs)
    resolution_stats = reporting_repo.get_resolution_time_stats(**filter_kwargs)
    sla_ticket_data = reporting_repo.get_tickets_for_sla_stats(**filter_kwargs)
    org_counts = reporting_repo.get_ticket_counts_by_organization(
        date_from=date_from, date_to=date_to,
    )
    avg_response_time = reporting_repo.get_avg_first_staff_response_time(**filter_kwargs)
    avg_comments = reporting_repo.get_avg_comments_per_ticket(**filter_kwargs)

    # Compute SLA in the view (VIEW ORCHESTRATION)
    now = timezone.now()
    fr_statuses, res_statuses = _compute_sla_for_tickets(sla_ticket_data, now)
    sla_compliance = reporting_service.compute_sla_compliance_from_statuses(
        first_response_statuses=fr_statuses,
        resolution_statuses=res_statuses,
    )

    # Build display structures via pure service
    summary_cards = reporting_service.build_summary_cards(
        status_counts=status_counts,
        sla_compliance=sla_compliance,
        resolution_stats=resolution_stats,
    )
    status_breakdown = reporting_service.build_status_breakdown(status_counts)
    urgency_breakdown = reporting_service.build_urgency_breakdown(urgency_counts)
    category_breakdown = reporting_service.build_category_breakdown(category_counts)
    org_breakdown = reporting_service.build_organization_breakdown(org_counts)

    # Open ticket age distribution (independent of date filters per spec §2.4)
    age_counts = reporting_repo.get_open_ticket_age_distribution(
        organization_id=org_filter_id, now=now,
    )
    chart_status = reporting_service.build_chart_data_status(status_breakdown)
    chart_urgency = reporting_service.build_chart_data_urgency(urgency_breakdown)
    chart_age = reporting_service.build_chart_data_age_distribution(
        reporting_service.build_age_distribution_breakdown(age_counts)
    )

    # Org list for filter dropdown
    organizations = organizations_repo.list_organizations(active_only=True)

    return render(request, "tickets/dashboard.html", {
        "summary_cards": summary_cards,
        "sla_compliance": sla_compliance,
        "status_breakdown": status_breakdown,
        "urgency_breakdown": urgency_breakdown,
        "category_breakdown": category_breakdown,
        "org_breakdown": org_breakdown,
        "chart_status_json": chart_status,
        "chart_urgency_json": chart_urgency,
        "chart_age_distribution_json": chart_age,
        "chart_age_as_of": now,
        "date_from_str": date_from_str,
        "date_to_str": date_to_str,
        "show_org_filter": True,
        "organizations": organizations,
        "selected_org_id": str(org_filter_id) if org_filter_id else "",
        "csv_export_url": _build_csv_export_url(request),
        "avg_response_time": reporting_service.format_duration(avg_response_time.get("avg_seconds")),
        "avg_response_time_count": avg_response_time.get("count", 0),
        "avg_comments_per_ticket": avg_comments.get("avg_comments", 0.0),
        "avg_comments_ticket_count": avg_comments.get("ticket_count", 0),
    })


@login_required
@require_GET
def org_admin_dashboard_view(request):
    """Org-admin dashboard -- scoped to their organization."""
    if not request.user.is_org_admin or request.user.organization_id is None:
        return HttpResponseForbidden()

    date_from, date_to, date_from_str, date_to_str = _parse_date_filters(request)
    org_id = request.user.organization_id

    filter_kwargs = {
        "organization_id": org_id,
        "date_from": date_from,
        "date_to": date_to,
    }

    # Fetch aggregated data from reporting repo
    status_counts = reporting_repo.get_ticket_counts_by_status(**filter_kwargs)
    urgency_counts = reporting_repo.get_ticket_counts_by_urgency(**filter_kwargs)
    category_counts = reporting_repo.get_ticket_counts_by_category(**filter_kwargs)
    resolution_stats = reporting_repo.get_resolution_time_stats(**filter_kwargs)
    sla_ticket_data = reporting_repo.get_tickets_for_sla_stats(**filter_kwargs)

    # Compute SLA in the view (VIEW ORCHESTRATION)
    now = timezone.now()
    fr_statuses, res_statuses = _compute_sla_for_tickets(sla_ticket_data, now)
    sla_compliance = reporting_service.compute_sla_compliance_from_statuses(
        first_response_statuses=fr_statuses,
        resolution_statuses=res_statuses,
    )

    # Build display structures via pure service
    summary_cards = reporting_service.build_summary_cards(
        status_counts=status_counts,
        sla_compliance=sla_compliance,
        resolution_stats=resolution_stats,
    )
    status_breakdown = reporting_service.build_status_breakdown(status_counts)
    urgency_breakdown = reporting_service.build_urgency_breakdown(urgency_counts)
    category_breakdown = reporting_service.build_category_breakdown(category_counts)

    # Open ticket age distribution (independent of date filters per spec §2.4)
    age_counts = reporting_repo.get_open_ticket_age_distribution(
        organization_id=org_id, now=now,
    )
    chart_status = reporting_service.build_chart_data_status(status_breakdown)
    chart_urgency = reporting_service.build_chart_data_urgency(urgency_breakdown)
    chart_age = reporting_service.build_chart_data_age_distribution(
        reporting_service.build_age_distribution_breakdown(age_counts)
    )

    # Service line distribution (only if org has service_line tickets)
    service_line_counts = reporting_repo.get_ticket_counts_by_service_line(**filter_kwargs)
    service_line_breakdown = reporting_service.build_service_line_breakdown(service_line_counts) if service_line_counts else []
    chart_service_line = reporting_service.build_chart_data_service_line(service_line_breakdown) if service_line_breakdown else {}

    return render(request, "tickets/dashboard.html", {
        "summary_cards": summary_cards,
        "sla_compliance": sla_compliance,
        "status_breakdown": status_breakdown,
        "urgency_breakdown": urgency_breakdown,
        "category_breakdown": category_breakdown,
        "org_breakdown": [],
        "chart_status_json": chart_status,
        "chart_urgency_json": chart_urgency,
        "chart_age_distribution_json": chart_age,
        "chart_age_as_of": now,
        "service_line_breakdown": service_line_breakdown,
        "chart_service_line_json": chart_service_line,
        "date_from_str": date_from_str,
        "date_to_str": date_to_str,
        "show_org_filter": False,
        "organizations": [],
        "selected_org_id": "",
        "csv_export_url": _build_csv_export_url(request, organization_id=org_id),
    })


def _csv_row(values):
    """Format a list of values as a single CSV row string."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(values)
    return output.getvalue()


def _csv_rows_generator(ticket_iter):
    """Generate CSV rows from ticket iterator."""
    # Header row
    yield _csv_row([
        "Reference",
        "Title",
        "Status",
        "Urgency",
        "Category",
        "Subcategory",
        "Pathway",
        "Service Line",
        "Organization",
        "Requester Email",
        "Requester Name",
        "Assignee Email",
        "Assignee Name",
        "On Behalf Of",
        "Resolution Type",
        "Created",
        "Reviewed",
        "Started",
        "Resolved",
        "Comment Count",
        "Last Comment At",
    ])

    for row in ticket_iter:
        requester_name = ("%s %s" % (
            row.get("requester_first") or "",
            row.get("requester_last") or "",
        )).strip()
        assignee_name = ("%s %s" % (
            row.get("assignee_first") or "",
            row.get("assignee_last") or "",
        )).strip()

        yield _csv_row([
            "TK-%08d" % row["reference_number"],
            row["title"],
            row["status"],
            row["urgency"],
            row.get("category") or "",
            row.get("subcategory") or "",
            row["pathway"],
            row.get("service_line") or "",
            row.get("org_name") or "",
            row.get("requester_email_val") or "",
            requester_name,
            row.get("assignee_email_val") or "",
            assignee_name,
            "Yes" if row.get("opened_on_behalf") else "No",
            row.get("resolution_type") or "",
            row["created_at"].isoformat() if row.get("created_at") else "",
            row["triaged_at"].isoformat() if row.get("triaged_at") else "",
            row["started_at"].isoformat() if row.get("started_at") else "",
            row["resolved_at"].isoformat() if row.get("resolved_at") else "",
            row.get("comment_count", 0),
            row["last_comment_at"].isoformat() if row.get("last_comment_at") else "",
        ])


@login_required
@require_GET
def dashboard_csv_export_view(request):
    """Stream a CSV export of tickets matching current filters."""
    # Access control: staff or org-admin
    is_staff = request.user.role in STAFF_ROLES
    is_org_admin = request.user.is_org_admin and request.user.organization_id is not None

    if not is_staff and not is_org_admin:
        return HttpResponseForbidden()

    date_from, date_to, _, _ = _parse_date_filters(request)

    # Determine org scope
    if is_staff:
        org_filter_str = request.GET.get("org", "").strip()
        try:
            organization_id = UUID(org_filter_str) if org_filter_str else None
        except ValueError:
            organization_id = None
    else:
        # Org admin: forced to their org
        organization_id = request.user.organization_id

    ticket_iter = reporting_repo.get_tickets_for_csv_export(
        organization_id=organization_id,
        date_from=date_from,
        date_to=date_to,
    )

    response = StreamingHttpResponse(
        _csv_rows_generator(ticket_iter),
        content_type="text/csv",
    )
    response["Content-Disposition"] = 'attachment; filename="tickets_export.csv"'
    return response
