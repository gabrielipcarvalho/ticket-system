"""
Markdown rendering pipeline for ticket comments.

Pure service — zero Django imports. Uses markdown-it-py for parsing
and nh3 for HTML sanitization to prevent XSS.
"""

import nh3
from markdown_it import MarkdownIt
from mdit_py_plugins.tasklists import tasklists_plugin

from tickets.constants.mentions import MENTION_PATTERN

# Module-level parser singleton — stateless per render, thread-safe.
_md = MarkdownIt("commonmark", {"breaks": True, "html": False})
_md.enable(["table", "strikethrough"])
tasklists_plugin(_md)

# Allowlisted HTML tags and attributes for nh3 sanitization.
_ALLOWED_TAGS = {
    "p", "br", "strong", "em", "del", "s",
    "h1", "h2", "h3", "h4", "h5", "h6",
    "ul", "ol", "li",
    "blockquote", "pre", "code",
    "a", "hr",
    "table", "thead", "tbody", "tr", "th", "td",
    "input",  # for task list checkboxes
    "span",   # for @mention rendering
}

_ALLOWED_ATTRIBUTES: dict[str, set[str]] = {
    "a": {"href", "title"},
    "input": {"type", "checked", "disabled"},
    "th": {"style"},
    "td": {"style"},
    "span": {"class", "data-mention-id"},
}

_ALLOWED_URL_SCHEMES = {"http", "https", "mailto"}


# Unique prefix/suffix for mention placeholders — unlikely to appear in text.
_MENTION_PREFIX = "XMNTN"
_MENTION_SUFFIX = "XENDM"


def _extract_and_replace_mentions(body: str) -> tuple[str, dict[str, tuple[str, str]]]:
    """
    Replace @[Name](uuid) patterns with opaque text placeholders before markdown.

    Returns (body_with_placeholders, {placeholder_key: (name, uuid)}).
    Placeholders are alphanumeric tokens so markdown-it-py treats them as
    plain text and does not transform them into links.
    """
    mentions: dict[str, tuple[str, str]] = {}
    counter = 0

    def _replacer(match):
        nonlocal counter
        name = match.group(1)
        user_id = match.group(2)
        key = f"{_MENTION_PREFIX}{counter}{_MENTION_SUFFIX}"
        mentions[key] = (name, user_id)
        counter += 1
        return key

    return MENTION_PATTERN.sub(_replacer, body), mentions


def _restore_mention_spans(html: str, mentions: dict[str, tuple[str, str]]) -> str:
    """Replace mention placeholders with HTML span tags."""
    for key, (name, user_id) in mentions.items():
        span = (
            f'<span class="mention" data-mention-id="{user_id}">'
            f"@{name}</span>"
        )
        html = html.replace(key, span)
    return html


def render_markdown(raw_body: str) -> str:
    """
    Render Markdown to sanitized HTML.

    Pipeline:
    1. Extract @mentions into placeholders (prevents markdown link parsing)
    2. Render Markdown via markdown-it-py
    3. Restore mention placeholders as <span> tags
    4. Sanitize via nh3 (span with class/data-mention-id is allowlisted)

    Returns safe HTML suitable for |safe template filter output.
    Empty input returns empty string.
    """
    if not raw_body:
        return ""

    # Step 1: Extract mentions before markdown parsing
    body_with_placeholders, mentions = _extract_and_replace_mentions(raw_body)

    # Step 2: Render markdown
    html = _md.render(body_with_placeholders)

    # Step 3: Restore mention spans
    if mentions:
        html = _restore_mention_spans(html, mentions)

    # Step 4: Sanitize
    sanitized = nh3.clean(
        html,
        tags=_ALLOWED_TAGS,
        attributes=_ALLOWED_ATTRIBUTES,
        url_schemes=_ALLOWED_URL_SCHEMES,
        link_rel="noopener noreferrer",
    )

    return sanitized
