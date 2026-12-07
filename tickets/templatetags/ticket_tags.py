from datetime import timedelta

from django import template
from django.utils import timezone as django_tz
from django.utils.timesince import timesince

from tickets.constants.sla import SlaStatus
from tickets.constants.status import TicketStatus
from tickets.constants.service_lines import ServiceLine
from tickets.constants.urgency import Urgency

register = template.Library()


@register.simple_tag(takes_context=True)
def query_string(context, **kwargs):
    """Build query string preserving current GET params, overriding with kwargs."""
    request = context["request"]
    params = request.GET.copy()
    for key, value in kwargs.items():
        if value == "" or value is None:
            params.pop(key, None)
        else:
            params[key] = str(value)
    qs = params.urlencode()
    return f"?{qs}" if qs else ""


@register.simple_tag(takes_context=True)
def sort_url(context, field):
    """Return URL toggling sort direction for field. Resets page to 1."""
    request = context["request"]
    params = request.GET.copy()
    current = params.get("ordering", "-created_at")
    params["ordering"] = f"-{field}" if current == field else field
    params["page"] = "1"
    return f"?{params.urlencode()}"


@register.simple_tag
def sort_indicator(current_ordering, field):
    """Return 'asc', 'desc', or '' for sort direction indicator."""
    if current_ordering == field:
        return "asc"
    elif current_ordering == f"-{field}":
        return "desc"
    return ""

# Short labels for table columns and detail views.
# PATHWAY_META in views.py uses action-oriented labels for selection cards
# (e.g., "Ask a Question") — these are intentionally shorter for compact display.
PATHWAY_LABELS = {
    "issue": "Ticket",
    "request": "Services",
    "question": "Question",
    "suggestion": "Suggestion",
}


@register.filter
def pathway_label(value):
    """Convert pathway enum value to human-readable display label."""
    return PATHWAY_LABELS.get(value, value.replace("_", " ").title())


@register.filter
def status_label(value):
    """Convert status enum value to human-readable label."""
    try:
        return TicketStatus(value).label
    except ValueError:
        return value.replace("_", " ").title()


@register.filter
def urgency_label(value):
    """Convert urgency enum value to human-readable label."""
    try:
        return Urgency(value).label
    except ValueError:
        return value.replace("_", " ").title()



_SERVICE_LINE_SHORT = {
    "product": "Product",
    "it_general": "General IT",
}


@register.filter
def service_line_label(value):
    """Convert service_line enum value to a short display label."""
    return _SERVICE_LINE_SHORT.get(value, value.replace("_", " ").title() if value else "")



@register.filter
def localtime_tag(value, fmt="datetime"):
    """Render a datetime as a <time> tag for client-side timezone conversion.
    
    fmt options: 'datetime' (M d, Y H:i), 'date' (M d, Y), 'short' (H:i)
    """
    if not value:
        return ""
    try:
        iso = value.isoformat()
    except (AttributeError, ValueError):
        return str(value)
    from django.utils.safestring import mark_safe
    return mark_safe(f'<time datetime="{iso}" data-fmt="{fmt}">{value.strftime("%b %d, %Y %H:%M") if fmt == "datetime" else value.strftime("%b %d, %Y")}</time>')


TRANSITION_LABELS = {
    "triage": "Review",
    "start": "Start Work",
    "resolve": "Resolve",
    "reopen": "Reopen",
    "back_to_triage": "Back to Review",
    "cancel": "Cancel",
}


@register.filter
def transition_label(value):
    """Convert transition action name to button label."""
    return TRANSITION_LABELS.get(value, value.replace("_", " ").title())


# ── SLA Filters ─────────────────────────────────────────────────────

_SLA_BADGE_CLASSES = {
    SlaStatus.ON_TRACK: "bg-emerald-500/10 text-emerald-400 border border-emerald-500/20",
    SlaStatus.MET: "bg-emerald-500/10 text-emerald-400 border border-emerald-500/20",
    SlaStatus.AT_RISK: "bg-amber-500/10 text-amber-400 border border-amber-500/20",
    SlaStatus.BREACHED: "bg-red-500/10 text-red-400 border border-red-500/20",
    SlaStatus.NOT_APPLICABLE: "bg-gray-500/10 text-gray-400 border border-gray-500/20",
}

_SLA_LABELS = {
    SlaStatus.ON_TRACK: "On Track",
    SlaStatus.MET: "Met",
    SlaStatus.AT_RISK: "At Risk",
    SlaStatus.BREACHED: "Breached",
    SlaStatus.NOT_APPLICABLE: "N/A",
}


@register.filter
def sla_badge_class(value):
    """Return CSS classes for an SLA status badge."""
    if isinstance(value, str):
        try:
            value = SlaStatus(value)
        except ValueError:
            return _SLA_BADGE_CLASSES[SlaStatus.NOT_APPLICABLE]
    return _SLA_BADGE_CLASSES.get(value, _SLA_BADGE_CLASSES[SlaStatus.NOT_APPLICABLE])


@register.filter
def sla_label(value):
    """Return human-readable label for an SLA status."""
    if isinstance(value, str):
        try:
            value = SlaStatus(value)
        except ValueError:
            return "N/A"
    return _SLA_LABELS.get(value, "N/A")


@register.filter
def dict_lookup(d, key):
    """Look up a variable key in a dict. Templates cannot do d[var] natively."""
    if isinstance(d, dict):
        return d.get(key) or d.get(str(key))
    return None


@register.filter
def in_set(value, the_set):
    """Check if str(value) is in a set or dict."""
    if the_set is None:
        return False
    return str(value) in the_set


@register.filter
def duration_short(value):
    """Format a timedelta as a short human-readable string (e.g. '2h 30m', '3d 4h')."""
    if not isinstance(value, timedelta):
        return ""
    total_seconds = int(value.total_seconds())
    if total_seconds < 0:
        return "0m"

    days = total_seconds // 86400
    hours = (total_seconds % 86400) // 3600
    minutes = (total_seconds % 3600) // 60

    if days > 0:
        if hours > 0:
            return "%dd %dh" % (days, hours)
        return "%dd" % days
    if hours > 0:
        if minutes > 0:
            return "%dh %dm" % (hours, minutes)
        return "%dh" % hours
    return "%dm" % minutes


@register.filter
def initials(name):
    """Extract 2-letter initials from a name. 'John Doe' -> 'JD'."""
    parts = str(name).strip().split()
    if len(parts) >= 2:
        return (parts[0][0] + parts[-1][0]).upper()
    elif parts:
        return parts[0][:2].upper()
    return "??"


@register.filter
def startswith(value, prefix):
    """Check if a string value starts with a given prefix."""
    return str(value).startswith(str(prefix))


# ── Kanban Filters ─────────────────────────────────────────────────

_URGENCY_STRIPE = {
    "critical": "bg-red-500",
    "high": "bg-amber-500",
    "medium": "bg-blue-500",
    "low": "bg-gray-400",
    "unset": "bg-gray-600",
}


@register.filter
def urgency_stripe_class(value):
    """Return Tailwind background class for the urgency left stripe on a Kanban card."""
    return _URGENCY_STRIPE.get(value, _URGENCY_STRIPE["unset"])


@register.filter
def time_ago(value):
    """Format a datetime as short relative time (e.g. '2 hours ago')."""
    if not value:
        return ""
    try:
        result = timesince(value, django_tz.now())
    except (ValueError, TypeError):
        return ""
    # timesince returns "2 hours, 3 minutes" — take first unit only
    short = result.split(",")[0].strip()
    return "%s ago" % short


_DUE_DATE_BADGE = {
    "overdue": "text-red-400 bg-red-500/10 border border-red-500/20",
    "approaching": "text-amber-400 bg-amber-500/10 border border-amber-500/20",
    "on_time": "text-gray-500",
    "met": "text-emerald-400 bg-emerald-500/10 border border-emerald-500/20",
    "none": "",
}

_DUE_DATE_LABELS = {
    "overdue": "Overdue",
    "approaching": "Due soon",
    "on_time": "On track",
    "met": "Met",
    "none": "",
}


@register.filter
def due_date_badge_class(value):
    """Return Tailwind classes for a due date status badge."""
    return _DUE_DATE_BADGE.get(value, "")


@register.filter
def due_date_label(value):
    """Return human-readable label for a due date status."""
    return _DUE_DATE_LABELS.get(value, "")


_STALENESS_OPACITY = {
    "fresh": "",
    "aging": "opacity-95",
    "stale": "opacity-80",
    "dormant": "opacity-75",
}


@register.filter
def staleness_opacity_class(value):
    """Return Tailwind opacity class for a staleness level."""
    return _STALENESS_OPACITY.get(value, "")


@register.filter
def filesizeformat(value):
    """Format a byte count as a human-readable file size (e.g. '1.2 MB')."""
    try:
        size = int(value)
    except (TypeError, ValueError):
        return ""
    if size < 1024:
        return "%d B" % size
    elif size < 1024 * 1024:
        return "%.1f KB" % (size / 1024)
    elif size < 1024 * 1024 * 1024:
        return "%.1f MB" % (size / (1024 * 1024))
    else:
        return "%.1f GB" % (size / (1024 * 1024 * 1024))


SUGGESTION_STATUS_LABELS = {
    "open": "Open",
    "planning": "Planning",
    "in_progress": "In Progress",
    "shipped": "Shipped",
    "declined": "Declined",
}

SUGGESTION_STATUS_CLASSES = {
    "open": "bg-blue-500/10 text-blue-400 border border-blue-500/20",
    "planning": "bg-violet-500/10 text-violet-400 border border-violet-500/20",
    "in_progress": "bg-amber-500/10 text-amber-400 border border-amber-500/20",
    "shipped": "bg-emerald-500/10 text-emerald-400 border border-emerald-500/20",
    "declined": "bg-gray-500/10 text-gray-400 border border-gray-500/20",
}


@register.filter
def suggestion_status_label(value):
    """Convert suggestion status to human-readable label."""
    return SUGGESTION_STATUS_LABELS.get(value, value.replace("_", " ").title())


@register.filter
def suggestion_status_class(value):
    """Return Tailwind class string for a suggestion status badge."""
    return SUGGESTION_STATUS_CLASSES.get(
        value,
        "bg-gray-500/10 text-gray-400 border border-gray-500/20",
    )
