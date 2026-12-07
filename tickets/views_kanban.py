import logging
from urllib.parse import urlparse
from uuid import UUID

from django.conf import settings as django_settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods
from django_ratelimit.decorators import ratelimit

from accounts.constants.roles import STAFF_ROLES
from tickets.views import TICKET_VIEW_COOKIE, TICKET_VIEW_COOKIE_MAX_AGE
from tickets.constants.pathways import Pathway
from tickets.constants.status import TicketStatus, get_valid_transitions
from tickets.constants.urgency import Urgency
from tickets.repos import checklists_repo, custom_fields_repo, labels_repo, organizations_repo, tickets_repo, users_repo
from tickets.repos.errors import ConflictError, NotFoundError, WriteFailedError
from tickets.services.kanban import (
    ALL_SWIMLANE_CHOICES,
    BOARD_SORT_KEYS,
    COLUMN_MODE_CHOICES,
    COLUMN_MODES,
    DEFAULT_COLUMN_MODE,
    DEFAULT_SORT_KEY,
    SORT_CHOICES,
    VALID_SWIMLANES,
    annotate_disabled_swimlanes,
)
from tickets.services.due_date import compute_due_date_status, compute_staleness_level
from tickets.services.kanban import build_board
from tickets.services.sla import compute_sla_summary

logger = logging.getLogger(__name__)

BOARD_TICKET_LIMIT = 500
BOARD_PREF_COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # 1 year


@login_required
@ratelimit(key="user", rate="60/m", method="GET", block=True)
@require_GET
def kanban_board_view(request):
    """Staff-only Kanban board view."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()

    # ── Parse and validate query params (cookie fallback) ────────
    column_mode = request.GET.get("column_mode", "").strip()
    if column_mode not in COLUMN_MODES:
        column_mode = request.COOKIES.get("ts_board_col", "").strip()
        if column_mode not in COLUMN_MODES:
            column_mode = DEFAULT_COLUMN_MODE

    swimlane_mode = request.GET.get("swimlane", "").strip()
    valid_sw = VALID_SWIMLANES.get(column_mode, {"none"})
    if swimlane_mode not in valid_sw:
        swimlane_mode = request.COOKIES.get("ts_board_sw", "").strip()
        if swimlane_mode not in valid_sw:
            swimlane_mode = "none"

    sort_key = request.GET.get("sort", "").strip()
    if sort_key not in BOARD_SORT_KEYS:
        sort_key = request.COOKIES.get("ts_board_sort", "").strip()
        if sort_key not in BOARD_SORT_KEYS:
            sort_key = DEFAULT_SORT_KEY

    sort_direction = request.GET.get("sort_dir", "").strip()
    if sort_direction not in ("asc", "desc"):
        sort_direction = request.COOKIES.get("ts_board_dir", "").strip()
        if sort_direction not in ("asc", "desc"):
            sort_direction = "desc"

    # Filter params — validated against enum choices
    search = request.GET.get("q", "").strip() or None

    status_filter = request.GET.get("status", "").strip() or None
    if status_filter and status_filter not in {c[0] for c in TicketStatus.choices}:
        status_filter = None

    urgency_filter = request.GET.get("urgency", "").strip() or None
    if urgency_filter and urgency_filter not in {c[0] for c in Urgency.choices}:
        urgency_filter = None

    pathway_filter = request.GET.get("pathway", "").strip() or None
    if pathway_filter and pathway_filter not in {c[0] for c in Pathway.choices}:
        pathway_filter = None

    org_filter = request.GET.get("org", "").strip() or None
    if org_filter:
        try:
            UUID(org_filter)
        except ValueError:
            org_filter = None

    assignee_filter = request.GET.get("assignee", "").strip() or None
    if assignee_filter:
        try:
            UUID(assignee_filter)
        except ValueError:
            assignee_filter = None

    # Label filter (multi-select, AND logic)
    label_filter_ids = []
    for lid in request.GET.getlist("label"):
        try:
            label_filter_ids.append(UUID(lid.strip()))
        except ValueError:
            pass

    # ── Fetch data (6 app queries with labels) ──────────────────
    repo_kwargs = dict(
        status=status_filter,
        urgency=urgency_filter,
        pathway=pathway_filter,
        search=search,
        hide_resolved=request.user.hide_resolved,
        hide_cancelled=request.user.hide_cancelled,
    )
    if org_filter:
        repo_kwargs["organization_id"] = UUID(org_filter)
    if assignee_filter:
        repo_kwargs["assignee_user_id"] = UUID(assignee_filter)  # Phase 8: M2M-aware

    # Fetch 501 to detect cap without separate count query — with_assignees=True for multi-assignee swimlanes
    tickets = tickets_repo.list_tickets(**repo_kwargs, limit=BOARD_TICKET_LIMIT + 1, with_assignees=True)
    capped = len(tickets) > BOARD_TICKET_LIMIT
    if capped:
        tickets = tickets[:BOARD_TICKET_LIMIT]

    ticket_ids = [t.id for t in tickets]

    # SLA map (pure computation — no DB)
    now = timezone.now()
    sla_map = {}
    for t in tickets:
        sla_map[t.id] = compute_sla_summary(
            urgency=t.urgency,
            created_at=t.created_at,
            triaged_at=t.triaged_at,
            resolved_at=t.resolved_at,
            status=t.status,
            now=now,
        )

    # Labels map (+1 query)
    labels_map = labels_repo.get_ticket_labels_map(ticket_ids)

    # Apply label filter (AND logic — single batch query)
    if label_filter_ids:
        matching_tids = set(labels_repo.list_tickets_by_labels(label_filter_ids))
        tickets = [t for t in tickets if t.id in matching_tids]
        ticket_ids = [t.id for t in tickets]

    unread_map = tickets_repo.get_unread_counts(ticket_ids, request.user.id)
    last_activity_map = tickets_repo.get_last_activity_map(ticket_ids)

    # Due date + staleness maps (pure computation — no DB)
    due_date_map = {}
    staleness_map = {}
    for t in tickets:
        due_date_map[str(t.id)] = compute_due_date_status(
            due_date=t.due_date,
            resolved_at=t.resolved_at,
            status=t.status,
            now=now,
        )
        la = last_activity_map.get(t.id)
        staleness_map[str(t.id)] = compute_staleness_level(
            last_activity=la,
            status=t.status,
            now=now,
        )

    # Checklist progress (+1 query)
    checklist_progress_map = checklists_repo.get_checklist_progress(ticket_ids)

    # Custom fields map (+1 query)
    custom_values_map = custom_fields_repo.get_ticket_values_map(ticket_ids)

    organizations = organizations_repo.list_organizations(active_only=True)
    staff_users = users_repo.list_staff_users()
    all_labels = labels_repo.list_labels()
    all_custom_fields = custom_fields_repo.list_fields()

    # ── Build board (pure service) ──────────────────────────────
    board_data = build_board(
        tickets=tickets,
        column_mode=column_mode,
        swimlane_mode=swimlane_mode,
        sort_key=sort_key,
        sort_direction=sort_direction,
        organizations=organizations,
        staff_users=staff_users,
        sla_map=sla_map,
        wip_config=getattr(django_settings, "KANBAN_WIP_LIMITS", {}),
        last_activity_map=last_activity_map,
    )

    # Build tickets_by_id for template lookup
    tickets_by_id = {str(t.id): t for t in tickets}

    response = render(request, "tickets/kanban_board.html", {
        "board_data": board_data,
        "tickets_by_id": tickets_by_id,
        "sla_map": sla_map,
        "unread_map": unread_map,
        "last_activity_map": last_activity_map,
        "labels_map": labels_map,
        "all_labels": all_labels,
        "due_date_map": due_date_map,
        "staleness_map": staleness_map,
        "checklist_progress_map": checklist_progress_map,
        "custom_values_map": custom_values_map,
        "all_custom_fields": all_custom_fields,
        "capped": capped,
        "organizations": organizations,
        "staff_users": staff_users,
        # Current filter state (for filter bar)
        "column_mode": column_mode,
        "swimlane_mode": swimlane_mode,
        "sort_key": sort_key,
        "sort_direction": sort_direction,
        "search_query": request.GET.get("q", ""),
        "status_filter": status_filter or "",
        "urgency_filter": urgency_filter or "",
        "pathway_filter": pathway_filter or "",
        "org_filter": org_filter or "",
        "assignee_filter": assignee_filter or "",
        "label_filter_ids": [str(lid) for lid in label_filter_ids],
        # Choices for dropdowns
        "status_choices": TicketStatus.choices,
        "urgency_choices": Urgency.choices,
        "pathway_choices": Pathway.choices,
        "column_mode_choices": COLUMN_MODE_CHOICES,
        "swimlane_choices_annotated": annotate_disabled_swimlanes(
            ALL_SWIMLANE_CHOICES, VALID_SWIMLANES.get(column_mode, set())
        ),
        "sort_choices": SORT_CHOICES,
        # Form action for shared filter bar
        "form_action": "kanban_board",
        "is_board_view": True,
        "hide_resolved": request.user.hide_resolved,
        "hide_cancelled": request.user.hide_cancelled,
    })
    response.set_cookie(
        TICKET_VIEW_COOKIE, "board",
        max_age=TICKET_VIEW_COOKIE_MAX_AGE, httponly=True, samesite="Lax",
    )
    for cname, cval in [
        ("ts_board_col", column_mode),
        ("ts_board_sw", swimlane_mode),
        ("ts_board_sort", sort_key),
        ("ts_board_dir", sort_direction),
    ]:
        response.set_cookie(
            cname, cval,
            max_age=BOARD_PREF_COOKIE_MAX_AGE, httponly=True, samesite="Lax",
        )
    return response


@login_required
@ratelimit(key="user", rate="120/m", method="GET", block=True)
@require_GET
def kanban_card_actions_view(request, ref):
    """HTMX endpoint — return quick-action popover for a single ticket."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()

    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    transitions = get_valid_transitions(TicketStatus(ticket.status))
    staff_users = users_repo.list_staff_users() if ticket.status == "triaged" else []

    # Build the board URL with current filters for the `next` redirect
    next_url = request.META.get("HTTP_REFERER", "")
    # Only keep relative part
    if next_url:
        parsed = urlparse(next_url)
        next_url = parsed.path
        if parsed.query:
            next_url += "?" + parsed.query

    return render(request, "partials/_kanban_card_actions.html", {
        "ticket": ticket,
        "transitions": transitions,
        "staff_users": staff_users,
        "next_url": next_url,
    })


@login_required
@ratelimit(key="user", rate="60/m", method="GET", block=True)
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def label_management_view(request):
    """Staff-only label management — list and create labels."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()

    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        colour = request.POST.get("colour", "#8b5cf6").strip()
        description = request.POST.get("description", "").strip()
        org_id_str = request.POST.get("organization_id", "").strip()
        org_id = None
        if org_id_str:
            try:
                org_id = UUID(org_id_str)
            except ValueError:
                messages.error(request, "Invalid organization.")
                return redirect("label_management")

        if not name:
            messages.error(request, "Label name is required.")
            return redirect("label_management")

        try:
            labels_repo.create_label(
                name=name,
                colour=colour,
                description=description,
                organization_id=org_id,
                created_by_id=request.user.id,
            )
            messages.success(request, f"Label '{name}' created.")
        except ConflictError:
            messages.error(request, "A label with this name already exists.")
        except WriteFailedError as e:
            messages.error(request, str(e))
        return redirect("label_management")

    labels = labels_repo.list_labels()
    organizations = organizations_repo.list_organizations(active_only=True)
    return render(request, "tickets/label_management.html", {
        "labels": labels,
        "organizations": organizations,
    })


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["POST"])
def label_update_view(request, label_id):
    """Update a label's name, colour, or description."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()

    name = request.POST.get("name", "").strip() or None
    colour = request.POST.get("colour", "").strip() or None
    description = request.POST.get("description")
    if description is not None:
        description = description.strip() or None

    try:
        labels_repo.update_label(
            label_id,
            name=name,
            colour=colour,
            description=description,
        )
        messages.success(request, "Label updated.")
    except NotFoundError:
        messages.error(request, "Label not found.")
    except ConflictError:
        messages.error(request, "A label with this name already exists.")
    except WriteFailedError as e:
        messages.error(request, str(e))
    return redirect("label_management")


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["POST"])
def label_delete_view(request, label_id):
    """Delete a label."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()

    try:
        labels_repo.delete_label(label_id)
        messages.success(request, "Label deleted.")
    except NotFoundError:
        messages.error(request, "Label not found.")
    return redirect("label_management")


@login_required
@ratelimit(key="user", rate="60/m", method="GET", block=True)
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def custom_field_management_view(request):
    """Staff-only custom field management — list and create."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()

    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        field_type = request.POST.get("field_type", "text").strip()
        description = request.POST.get("description", "").strip()
        show_on_card = request.POST.get("show_on_card") == "on"
        is_filterable = request.POST.get("is_filterable") == "on"
        options_raw = request.POST.get("options", "").strip()
        options = [o.strip() for o in options_raw.split(",") if o.strip()] if options_raw else None
        org_id_str = request.POST.get("organization_id", "").strip()
        org_id = None
        if org_id_str:
            try:
                org_id = UUID(org_id_str)
            except ValueError:
                messages.error(request, "Invalid organization.")
                return redirect("custom_field_management")

        if not name:
            messages.error(request, "Field name is required.")
            return redirect("custom_field_management")

        try:
            custom_fields_repo.create_field(
                name=name,
                field_type=field_type,
                description=description,
                options=options,
                show_on_card=show_on_card,
                is_filterable=is_filterable,
                organization_id=org_id,
                created_by_id=request.user.id,
            )
            messages.success(request, f"Custom field '{name}' created.")
        except ConflictError:
            messages.error(request, "A field with this name already exists.")
        return redirect("custom_field_management")

    fields = custom_fields_repo.list_fields()
    organizations = organizations_repo.list_organizations(active_only=True)
    return render(request, "tickets/custom_field_management.html", {
        "fields": fields,
        "organizations": organizations,
        "field_type_choices": [
            ("text", "Text"),
            ("number", "Number"),
            ("dropdown", "Dropdown"),
            ("checkbox", "Checkbox"),
            ("date", "Date"),
        ],
    })
