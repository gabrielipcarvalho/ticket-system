"""Template filters for the custom dropdown component."""

import json

from django import template
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter(name="js_choices")
def js_choices(choices):
    """Convert (v, l) or (v, l, disabled) tuples to a JSON array literal safe for embedding
    in a JS expression INSIDE a single-quoted HTML attribute (`x-data='...'`).

    Apostrophes inside labels (e.g. "Bob's Team") would prematurely close the single-quoted
    attribute. We post-replace `'` with the JSON escape `\\u0027`, valid in both JSON and JS.
    """
    out = []
    for c in choices:
        if len(c) >= 3:
            out.append([str(c[0]), str(c[1]), bool(c[2])])
        else:
            out.append([str(c[0]), str(c[1])])
    return mark_safe(json.dumps(out).replace("'", "\\u0027"))


@register.filter(name="to_choices")
def to_choices(items, attrs="id,name"):
    """Convert iterable of objects to list of (val, label) tuples.

    Usage: {{ staff_users|to_choices:"id,full_name" }}

    If the resolved attribute is callable (e.g. Django stock User.get_full_name),
    it is invoked with no args.
    """
    val_attr, label_attr = [a.strip() for a in attrs.split(",")]

    def _resolve(obj, attr):
        v = getattr(obj, attr)
        return v() if callable(v) else v

    return [(str(_resolve(o, val_attr)), str(_resolve(o, label_attr))) for o in items]


@register.filter(name="as_choices")
def as_choices(values):
    """Convert a list of scalars into (v, v) tuples (e.g. cf.choices = ['a','b'] → [('a','a'), ('b','b')])."""
    return [(str(v), str(v)) for v in values]


@register.filter(name="prepend_empty")
def prepend_empty(choices, label):
    """Prepend an ('', label) tuple — typically used to add an 'All Statuses' / 'Unassigned' option."""
    return [("", str(label))] + list(choices)


@register.filter(name="custom_field_value")
def custom_field_value(custom_values, field_id):
    """Look up the value_text for a custom-field id in a list of TicketCustomValue DTOs."""
    for v in custom_values:
        if str(getattr(v, "field_id", "")) == str(field_id):
            return getattr(v, "value_text", "") or ""
    return ""


@register.filter(name="reverse_list")
def reverse_list(items):
    """Return items in reverse order — for newest-first rendering of assignees (Phase 7)."""
    return list(reversed(list(items)))


@register.filter(name="csv_choices")
def csv_choices(s):
    """Parse 'open:Open|planning:Planning' into [('open','Open'), ('planning','Planning')] for inline static choice lists."""
    if not s:
        return []
    return [tuple(p.split(":", 1)) for p in s.split("|") if ":" in p]
