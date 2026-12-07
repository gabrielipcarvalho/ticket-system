"""
Regression tests for the comment-edit modal's data-flow.

Bug history: clicking Edit on a comment used to scramble Markdown — every
quote, dash, <, >, &, =, ;, backtick, and non-ASCII codepoint rendered into
the textarea as literal `\\u00XX` text. Root cause: data-edit-body was
populated via {{ body|escapejs }}, but HTML attribute parsers don't decode
\\u00XX escapes, so the modal's replaceAll-only newline-decoder left every
other escape stranded in the textarea.

Fix: switched to Django's json_script filter — emits a sibling JSON island
per Edit button, parsed losslessly via JSON.parse in the modal.

These tests guard the data round-trip (server -> rendered HTML -> JSON island)
and the absence of the broken pattern.
"""

import json
import re
from datetime import timedelta

import pytest

from tickets.models import Ticket
from tickets.repos import comments_repo
from tickets.services.comment_rendering import render_markdown


# Body containing every character class that the old escapejs path corrupted.
DANGEROUS_BODY = (
    '- "Quoted phrase" with double quotes\n'
    "- 'Single' quotes too\n"
    "- HTML-ish: <div> & </div> and <script>alert(1)</script>\n"
    "- Equals = signs and semicolons; everywhere\n"
    "- Backticks: `inline code` and ```\nfenced\n```\n"
    "- Backslash \\ and arrow -> chars\n"
    "- LSEP  and PSEP  separators\n"
    "- Emoji 🎉 and accented café\n"
    "- Multi\nline\nbody"
)


@pytest.fixture
def ticket(org, user):
    return Ticket.objects.create(
        reference_number=99990777,
        title="Edit-modal data-flow test ticket",
        description="seed",
        pathway="issue",
        status="new",
        urgency="medium",
        requester=user,
        organization=org,
    )


@pytest.fixture
def dangerous_comment(ticket, user):
    return comments_repo.create_comment(
        ticket_id=ticket.id,
        author_id=user.id,
        body=DANGEROUS_BODY,
        body_rendered=render_markdown(DANGEROUS_BODY),
        comment_type="public",
    )


def _detail_url(ticket: Ticket) -> str:
    return f"/tickets/detail/{ticket.reference_number}/"


def _find_json_island(html: str, comment_id) -> str:
    """Return the raw JSON text of the json_script island for a given comment."""
    expected_id = f"cb-{comment_id}"
    pattern = (
        rf'<script id="{re.escape(expected_id)}" type="application/json">'
        r"(.*?)"
        r"</script>"
    )
    m = re.search(pattern, html, re.DOTALL)
    assert m is not None, f"json_script island id={expected_id!r} not found"
    return m.group(1)


@pytest.mark.django_db
class TestCommentEditModalData:
    """The modal's data flow must round-trip every Unicode codepoint losslessly."""

    def test_dangerous_body_round_trips_via_json_island(
        self, authenticated_client, ticket, dangerous_comment
    ):
        """Ticket detail page must embed the comment body as JSON that parses
        back to the exact original string."""
        resp = authenticated_client.get(_detail_url(ticket))
        assert resp.status_code == 200
        html = resp.content.decode("utf-8")

        raw_json = _find_json_island(html, dangerous_comment.id)
        parsed = json.loads(raw_json)
        assert parsed == DANGEROUS_BODY, (
            "JSON island content did not round-trip body byte-for-byte. "
            f"diff at index {next((i for i, (a, b) in enumerate(zip(parsed, DANGEROUS_BODY)) if a != b), -1)}"
        )

    def test_old_escapejs_attribute_is_gone(
        self, authenticated_client, ticket, dangerous_comment
    ):
        """The broken `data-edit-body=` attribute must not appear anywhere
        in rendered HTML — only the new `data-edit-body-id=` pointer."""
        resp = authenticated_client.get(_detail_url(ticket))
        html = resp.content.decode("utf-8")
        assert "data-edit-body=" not in html, (
            "Regression: the `data-edit-body=\"…\"` attribute is back. "
            "json_script island should be used instead."
        )
        assert "data-edit-body-id=" in html, (
            "Expected the new `data-edit-body-id=\"…\"` attribute on the Edit button."
        )

    def test_island_contains_no_stranded_unicode_escapes(
        self, authenticated_client, ticket, dangerous_comment
    ):
        """Inside the JSON island, dangerous chars must appear as JSON-decoded
        characters (not as literal `\\uXXXX` escape text). json_script only
        encodes <, >, &, U+2028, U+2029 — every other char is verbatim.

        Scoped to the island (not the whole page) per QA M1: _timeline.html:164
        legitimately uses ↑/↓ chars inside x-text bindings."""
        resp = authenticated_client.get(_detail_url(ticket))
        html = resp.content.decode("utf-8")
        raw_json = _find_json_island(html, dangerous_comment.id)

        # The dash/quote/backtick/= chars must be present verbatim, NOT as \u00XX.
        assert "-" in raw_json
        assert '\\"' in raw_json  # JSON-quoted double quote
        assert "`" in raw_json
        assert "=" in raw_json
        # Sanity: arbitrary printable chars are not over-escaped.
        assert "\\u002D" not in raw_json, "dash should be literal '-', not \\u002D"
        assert "\\u0027" not in raw_json, "apostrophe should be literal, not \\u0027"
        assert "\\u003D" not in raw_json, "equals should be literal, not \\u003D"
        # The five json_script-mandatory escapes ARE expected:
        assert "\\u003C" in raw_json, "json_script must escape '<' as \\u003C"
        assert "\\u003E" in raw_json, "json_script must escape '>' as \\u003E"
        assert "\\u0026" in raw_json, "json_script must escape '&' as \\u0026"
        assert "\\u2028" in raw_json, "json_script must escape U+2028"
        assert "\\u2029" in raw_json, "json_script must escape U+2029"

    def test_each_comment_gets_unique_island_id(
        self, authenticated_client, ticket, user
    ):
        """When a ticket has multiple editable comments, each must get a
        unique `id="cb-<uuid>"` JSON island."""
        c1 = comments_repo.create_comment(
            ticket_id=ticket.id, author_id=user.id,
            body="first body", body_rendered="<p>first body</p>",
            comment_type="public",
        )
        c2 = comments_repo.create_comment(
            ticket_id=ticket.id, author_id=user.id,
            body="second body", body_rendered="<p>second body</p>",
            comment_type="public",
        )
        c3 = comments_repo.create_comment(
            ticket_id=ticket.id, author_id=user.id,
            body="third body", body_rendered="<p>third body</p>",
            comment_type="public",
        )

        resp = authenticated_client.get(_detail_url(ticket))
        html = resp.content.decode("utf-8")

        for c, expected in [(c1, "first body"), (c2, "second body"), (c3, "third body")]:
            raw = _find_json_island(html, c.id)
            assert json.loads(raw) == expected, f"comment {c.id} round-trip failed"

        # Distinct ids
        ids = re.findall(r'<script id="(cb-[0-9a-f-]+)" type="application/json">', html)
        assert len(ids) == len(set(ids)), f"duplicate JSON island ids: {ids}"

    def test_script_tag_injection_is_neutralised(
        self, authenticated_client, ticket, user
    ):
        """A body containing literal `</script>` must NOT break out of the
        json_script island — Django's json_script escapes < > to \\u003C / \\u003E."""
        attack = "</script><script>alert('xss')</script>"
        c = comments_repo.create_comment(
            ticket_id=ticket.id, author_id=user.id,
            body=attack, body_rendered="<p>attack</p>",
            comment_type="public",
        )

        resp = authenticated_client.get(_detail_url(ticket))
        html = resp.content.decode("utf-8")

        # The literal `</script><script>` sequence (with intent to break out)
        # must not appear inside the JSON island.
        raw = _find_json_island(html, c.id)
        assert "</script>" not in raw
        assert "<script>" not in raw
        # Round-trip still works.
        assert json.loads(raw) == attack

    def test_expected_updated_at_round_trip(
        self, authenticated_client, ticket, dangerous_comment
    ):
        """Submitting an edit with the modal's `expected_updated_at` payload
        must succeed (happy path) and stale timestamps must be rejected
        (optimistic-concurrency check still works). Guards against silent
        regression in the hidden-input data flow per QA M2."""
        # Happy path: post with the comment's current updated_at.
        current_ts = dangerous_comment.updated_at.isoformat()
        url = f"/tickets/detail/{ticket.reference_number}/comment/{dangerous_comment.id}/edit/"
        resp = authenticated_client.post(
            url,
            {"body": "Successfully edited body", "expected_updated_at": current_ts},
        )
        assert resp.status_code == 302
        refreshed = comments_repo.get_comment(dangerous_comment.id)
        assert refreshed.body == "Successfully edited body"

        # Stale path: post with an old timestamp — must NOT overwrite.
        stale_ts = (refreshed.updated_at - timedelta(hours=1)).isoformat()
        resp2 = authenticated_client.post(
            url,
            {"body": "Should not stick", "expected_updated_at": stale_ts},
        )
        # Stale lock surfaces as a flash-message redirect, not 4xx.
        assert resp2.status_code == 302
        re_refreshed = comments_repo.get_comment(dangerous_comment.id)
        assert re_refreshed.body == "Successfully edited body", (
            "Stale expected_updated_at should not overwrite — optimistic "
            "concurrency guard regressed."
        )
