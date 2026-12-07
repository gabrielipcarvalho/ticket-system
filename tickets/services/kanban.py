"""
Pure Kanban board service — grouping, sorting, and swimlane logic.

Zero Django imports. Imports ONLY from tickets/constants/ and tickets/types/.
"""

from __future__ import annotations

from datetime import datetime, timezone

from tickets.types.dto import BoardColumn, BoardData, SwimlaneBucket
from tickets.types.repo_dto import OrganizationSummary, StaffUserSummary, TicketDetail


# ── Constants (pure) ────────────────────────────────────────────────

COLUMN_MODES = {"status", "org", "urgency"}
DEFAULT_COLUMN_MODE = "status"

# Valid swimlanes per column mode (can't swimlane by the same axis)
VALID_SWIMLANES: dict[str, set[str]] = {
    "status": {"none", "urgency", "org", "assignee", "service_line", "sla"},
    "org": {"none", "urgency", "status", "assignee", "service_line", "sla"},
    "urgency": {"none", "status", "org", "assignee", "service_line", "sla"},
}

BOARD_SORT_KEYS = {"urgency", "created_at", "updated_at", "title", "due_date"}
DEFAULT_SORT_KEY = "urgency"

_URGENCY_RANK: dict[str, int] = {
    "unset": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
    "critical": 4,
}

_STATUS_ORDER = ["new", "triaged", "in_progress", "resolved"]
_URGENCY_ORDER = ["critical", "high", "medium", "low", "unset"]

_STATUS_ACCENT: dict[str, str] = {
    "new": "text-blue-400",
    "triaged": "text-violet-400",
    "in_progress": "text-amber-400",
    "resolved": "text-emerald-400",
}

_STATUS_LABELS: dict[str, str] = {
    "new": "New",
    "triaged": "Reviewed",
    "in_progress": "In Progress",
    "resolved": "Resolved",
}

_URGENCY_ACCENT: dict[str, str] = {
    "critical": "text-red-400",
    "high": "text-amber-400",
    "medium": "text-blue-400",
    "low": "text-gray-400",
    "unset": "text-gray-500",
}

_URGENCY_LABELS: dict[str, str] = {
    "critical": "Critical",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
    "unset": "Unset",
}

# Dropdown choice lists for kanban_board.html
COLUMN_MODE_CHOICES: list[tuple[str, str]] = [
    ("status", "Status"),
    ("org", "Organisation"),
    ("urgency", "Urgency"),
]

ALL_SWIMLANE_CHOICES: list[tuple[str, str]] = [
    ("none", "None"),
    ("urgency", "Urgency"),
    ("org", "Organisation"),
    ("assignee", "Assignee"),
    ("status", "Status"),
    ("service_line", "Service Line"),
    ("sla", "SLA Status"),
]

SORT_CHOICES: list[tuple[str, str]] = [
    ("urgency", "Urgency"),
    ("created_at", "Created"),
    ("updated_at", "Updated"),
    ("title", "Title"),
    ("due_date", "Due Date"),
]


def annotate_disabled_swimlanes(
    swimlane_choices: list[tuple[str, str]],
    valid_set: set[str],
) -> list[tuple[str, str, bool]]:
    """Annotate swimlane choices with a `disabled` flag based on valid swimlanes for the current column mode."""
    return [(v, l, v not in valid_set) for v, l in swimlane_choices]


# ── Public API ──────────────────────────────────────────────────────


def build_board(
    *,
    tickets: list[TicketDetail],
    column_mode: str,
    swimlane_mode: str,
    sort_key: str,
    sort_direction: str,
    organizations: list[OrganizationSummary],
    staff_users: list[StaffUserSummary],
    sla_map: dict[str, dict] | None = None,
    wip_config: dict | None = None,
    last_activity_map: dict | None = None,
) -> BoardData:
    """Build the full board data structure from a flat ticket list."""
    # Validate/default modes
    if column_mode not in COLUMN_MODES:
        column_mode = DEFAULT_COLUMN_MODE

    valid_sw = VALID_SWIMLANES.get(column_mode, {"none"})
    if swimlane_mode not in valid_sw:
        swimlane_mode = "none"

    if sort_key not in BOARD_SORT_KEYS:
        sort_key = DEFAULT_SORT_KEY

    if sort_direction not in ("asc", "desc"):
        sort_direction = "desc"

    # Build org/staff lookup maps
    org_map = {str(o.id): o.name for o in organizations}
    staff_map = {str(u.id): u.full_name for u in staff_users}

    # Group tickets into columns
    grouped = _group_tickets(tickets, column_mode, org_map)

    # Build column headers (consistent across swimlanes) with WIP limits
    col_keys = list(grouped.keys())
    mode_wip = (wip_config or {}).get(column_mode, {})
    column_headers = [
        BoardColumn(
            key=k,
            label=_column_label(column_mode, k, org_map),
            accent_class=_column_accent(column_mode, k),
            ticket_ids=[],
            count=len(grouped[k]),
            wip_limit=mode_wip.get(k),
            wip_exceeded=len(grouped[k]) > mode_wip[k] if k in mode_wip else False,
        )
        for k in col_keys
    ]

    # Apply swimlanes
    if swimlane_mode == "none":
        # Single swimlane containing all columns
        columns = []
        for k in col_keys:
            sorted_tickets = _sort_tickets(grouped[k], sort_key, sort_direction, last_activity_map)
            columns.append(BoardColumn(
                key=k,
                label=_column_label(column_mode, k, org_map),
                accent_class=_column_accent(column_mode, k),
                ticket_ids=[str(t.id) for t in sorted_tickets],
                count=len(sorted_tickets),
            ))
        swimlanes = [SwimlaneBucket(
            key="all",
            label="All Tickets",
            columns=columns,
            total=len(tickets),
        )]
    else:
        swimlanes = _apply_swimlanes(
            grouped, col_keys, swimlane_mode, sort_key, sort_direction,
            org_map, staff_map, column_mode, sla_map or {}, last_activity_map,
        )

    return BoardData(
        column_mode=column_mode,
        swimlane_mode=swimlane_mode,
        swimlanes=swimlanes,
        column_headers=column_headers,
        total_tickets=len(tickets),
        capped=False,  # Set by view, not service
    )


# ── Grouping ────────────────────────────────────────────────────────


def _group_tickets(
    tickets: list[TicketDetail],
    column_mode: str,
    org_map: dict[str, str],
) -> dict[str, list[TicketDetail]]:
    """Group tickets by column axis. Returns ordered dict."""
    if column_mode == "status":
        return _group_by_status(tickets)
    elif column_mode == "org":
        return _group_by_org(tickets, org_map)
    elif column_mode == "urgency":
        return _group_by_urgency(tickets)
    return _group_by_status(tickets)


def _group_by_status(tickets: list[TicketDetail]) -> dict[str, list[TicketDetail]]:
    groups: dict[str, list[TicketDetail]] = {s: [] for s in _STATUS_ORDER}
    for t in tickets:
        key = t.status if t.status in groups else "new"
        groups[key].append(t)
    return groups


def _group_by_org(
    tickets: list[TicketDetail],
    org_map: dict[str, str],
) -> dict[str, list[TicketDetail]]:
    # Collect all org keys from tickets, sorted alphabetically by name
    org_keys_in_tickets: set[str] = set()
    for t in tickets:
        org_keys_in_tickets.add(str(t.organization_id) if t.organization_id else "unlinked")

    # Build ordered list: alphabetical by org name, "Unlinked" last
    named_keys = sorted(
        [k for k in org_keys_in_tickets if k != "unlinked"],
        key=lambda k: org_map.get(k, "").lower(),
    )
    if "unlinked" in org_keys_in_tickets:
        named_keys.append("unlinked")

    groups: dict[str, list[TicketDetail]] = {k: [] for k in named_keys}
    for t in tickets:
        key = str(t.organization_id) if t.organization_id else "unlinked"
        if key in groups:
            groups[key].append(t)
    return groups


def _group_by_urgency(tickets: list[TicketDetail]) -> dict[str, list[TicketDetail]]:
    groups: dict[str, list[TicketDetail]] = {u: [] for u in _URGENCY_ORDER}
    for t in tickets:
        key = t.urgency if t.urgency in groups else "unset"
        groups[key].append(t)
    return groups


# ── Swimlanes ───────────────────────────────────────────────────────


def _apply_swimlanes(
    grouped: dict[str, list[TicketDetail]],
    col_keys: list[str],
    swimlane_mode: str,
    sort_key: str,
    sort_direction: str,
    org_map: dict[str, str],
    staff_map: dict[str, str],
    column_mode: str = "status",
    sla_map: dict | None = None,
    last_activity_map: dict | None = None,
) -> list[SwimlaneBucket]:
    """Split each column's tickets into swimlane buckets."""
    # Collect all tickets to determine swimlane keys
    all_tickets = [t for col_tickets in grouped.values() for t in col_tickets]
    sw_keys = _swimlane_keys(all_tickets, swimlane_mode, org_map, staff_map)

    buckets = []
    for sw_key in sw_keys:
        columns = []
        sw_total = 0
        for col_key in col_keys:
            matching = [
                t for t in grouped.get(col_key, [])
                if _ticket_in_swimlane(t, sw_key, swimlane_mode, sla_map)
            ]
            sorted_matching = _sort_tickets(matching, sort_key, sort_direction, last_activity_map)
            sw_total += len(sorted_matching)
            columns.append(BoardColumn(
                key=col_key,
                label=_column_label(column_mode, col_key, org_map),
                accent_class=_column_accent(column_mode, col_key),
                ticket_ids=[str(t.id) for t in sorted_matching],
                count=len(sorted_matching),
            ))
        # Skip empty swimlane rows
        if sw_total > 0:
            buckets.append(SwimlaneBucket(
                key=sw_key,
                label=_swimlane_label(swimlane_mode, sw_key, org_map, staff_map),
                columns=columns,
                total=sw_total,
            ))
    return buckets


def _swimlane_key_for_ticket(
    ticket: TicketDetail,
    swimlane_mode: str,
    sla_map: dict | None = None,
) -> str | list[str]:
    """Extract the swimlane key for a ticket.

    Returns `list[str]` for `swimlane_mode == "assignee"` (one key per active assignee,
    falling back to the cache or "unassigned"); returns `str` for all other modes.
    """
    if swimlane_mode == "urgency":
        return ticket.urgency
    elif swimlane_mode == "org":
        return str(ticket.organization_id) if ticket.organization_id else "unlinked"
    elif swimlane_mode == "assignee":
        if ticket.assignees:
            return [str(a.user_id) for a in ticket.assignees]
        if ticket.assignee_id:
            return [str(ticket.assignee_id)]
        return ["unassigned"]
    elif swimlane_mode == "status":
        return ticket.status
    elif swimlane_mode == "service_line":
        return ticket.service_line or "not_set"
    elif swimlane_mode == "sla":
        if sla_map:
            sla_info = sla_map.get(ticket.id) or sla_map.get(str(ticket.id))
            if sla_info and isinstance(sla_info, dict):
                return sla_info.get("overall", "n_a")
        return "n_a"
    return "all"


def _ticket_in_swimlane(
    ticket: TicketDetail,
    sw_key: str,
    swimlane_mode: str,
    sla_map: dict | None = None,
) -> bool:
    """Match a ticket to a swimlane key, handling list (assignee) and scalar (others) returns."""
    keys = _swimlane_key_for_ticket(ticket, swimlane_mode, sla_map)
    if isinstance(keys, list):
        return sw_key in keys
    return keys == sw_key


def _swimlane_keys(
    tickets: list[TicketDetail],
    swimlane_mode: str,
    org_map: dict[str, str],
    staff_map: dict[str, str],
) -> list[str]:
    """Return ordered list of swimlane keys."""
    if swimlane_mode == "urgency":
        return list(_URGENCY_ORDER)
    elif swimlane_mode == "status":
        return list(_STATUS_ORDER)
    elif swimlane_mode == "org":
        seen: set[str] = set()
        for t in tickets:
            seen.add(str(t.organization_id) if t.organization_id else "unlinked")
        named = sorted(
            [k for k in seen if k != "unlinked"],
            key=lambda k: org_map.get(k, "").lower(),
        )
        if "unlinked" in seen:
            named.append("unlinked")
        return named
    elif swimlane_mode == "assignee":
        seen_ids: set[str] = set()
        for t in tickets:
            if t.assignees:
                for a in t.assignees:
                    seen_ids.add(str(a.user_id))
            elif t.assignee_id:
                seen_ids.add(str(t.assignee_id))
            else:
                seen_ids.add("unassigned")
        # Unassigned first, then alphabetical by name
        named_ids = sorted(
            [k for k in seen_ids if k != "unassigned"],
            key=lambda k: staff_map.get(k, "").lower(),
        )
        result = []
        if "unassigned" in seen_ids:
            result.append("unassigned")
        result.extend(named_ids)
        return result
    elif swimlane_mode == "service_line":
        return ["product", "it_general", "not_set"]
    elif swimlane_mode == "sla":
        return ["breached", "at_risk", "on_track", "met", "n_a"]
    return ["all"]


# ── Sorting ─────────────────────────────────────────────────────────


def _sort_tickets(
    tickets: list[TicketDetail],
    sort_key: str,
    sort_direction: str,
    last_activity_map: dict | None = None,
) -> list[TicketDetail]:
    """Sort tickets by the given key and direction."""
    reverse = sort_direction == "desc"

    if sort_key == "urgency":
        return sorted(tickets, key=lambda t: _URGENCY_RANK.get(t.urgency, 0), reverse=reverse)
    elif sort_key == "created_at":
        return sorted(tickets, key=lambda t: t.created_at, reverse=reverse)
    elif sort_key == "updated_at":
        _min_dt = datetime.min.replace(tzinfo=timezone.utc)
        _la = last_activity_map or {}
        return sorted(
            tickets,
            key=lambda t: _la.get(t.id) or t.updated_at or _min_dt,
            reverse=reverse,
        )
    elif sort_key == "title":
        return sorted(tickets, key=lambda t: t.title.lower(), reverse=reverse)
    elif sort_key == "due_date":
        _max_dt = datetime.max.replace(tzinfo=timezone.utc)
        return sorted(
            tickets,
            key=lambda t: (t.due_date is None, t.due_date or _max_dt),
            reverse=reverse,
        )
    return tickets


# ── Label / Accent helpers ──────────────────────────────────────────


def _column_label(column_mode: str, key: str, org_map: dict[str, str] | None = None) -> str:
    """Human-readable label for a column key."""
    if column_mode == "status":
        return _STATUS_LABELS.get(key, key.replace("_", " ").title())
    elif column_mode == "org":
        if key == "unlinked":
            return "Unlinked"
        return (org_map or {}).get(key, "Unknown Org")
    elif column_mode == "urgency":
        return _URGENCY_LABELS.get(key, key.replace("_", " ").title())
    return key


def _column_accent(column_mode: str, key: str) -> str:
    """Tailwind accent class for a column header."""
    if column_mode == "status":
        return _STATUS_ACCENT.get(key, "text-gray-400")
    elif column_mode == "urgency":
        return _URGENCY_ACCENT.get(key, "text-gray-400")
    return "text-gray-300"


def _swimlane_label(
    swimlane_mode: str,
    key: str,
    org_map: dict[str, str],
    staff_map: dict[str, str],
) -> str:
    """Human-readable label for a swimlane key."""
    if swimlane_mode == "urgency":
        return _URGENCY_LABELS.get(key, key)
    elif swimlane_mode == "status":
        return _STATUS_LABELS.get(key, key)
    elif swimlane_mode == "org":
        if key == "unlinked":
            return "Unlinked"
        return org_map.get(key, "Unknown Org")
    elif swimlane_mode == "assignee":
        if key == "unassigned":
            return "Unassigned"
        return staff_map.get(key, "Unknown Staff")
    elif swimlane_mode == "service_line":
        _sl_labels = {"product": "Product Support", "it_general": "General IT", "not_set": "Not Set"}
        return _sl_labels.get(key, key)
    elif swimlane_mode == "sla":
        _sla_labels = {"breached": "Breached", "at_risk": "At Risk", "on_track": "On Track", "met": "Met", "n_a": "N/A"}
        return _sla_labels.get(key, key)
    return "All Tickets"
