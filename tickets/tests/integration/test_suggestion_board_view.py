"""Integration tests for the Suggestion Board view (Phase 2)."""

import pytest

from accounts.models import User
from tickets.repos.suggestions_repo import create_suggestion, transition_suggestion
from tickets.repos.suggestion_votes_repo import vote_on_suggestion

pytestmark = pytest.mark.django_db


BOARD_URL = "/tickets/suggestions/"
HIDE_TOGGLE_URL = "/tickets/suggestions/hide-toggle/"
TICKET_LIST_URL = "/tickets/"


def _create_many_suggestions(org_admin_user, n: int, prefix: str = "S"):
    """Create n suggestions authored by org_admin_user."""
    created = []
    for i in range(n):
        s = create_suggestion(
            title=f"{prefix}{i:03d}",
            body=f"body {i}",
            body_rendered="",
            author_id=org_admin_user.id,
            author_organization_id=org_admin_user.organization_id,
        )
        created.append(s)
    return created


# ─── Permission / access (4 tests) ────────────────────────────────────


def test_staff_sees_all_columns(staff_authenticated_client, suggestion):
    response = staff_authenticated_client.get(BOARD_URL)
    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert ">Author<" in html
    assert ">Organization<" in html


def test_org_admin_does_not_see_author_column(
    org_admin_authenticated_client, suggestion,
):
    response = org_admin_authenticated_client.get(BOARD_URL)
    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert ">Author<" not in html


def test_org_admin_does_not_see_organization_column(
    org_admin_authenticated_client, suggestion,
):
    response = org_admin_authenticated_client.get(BOARD_URL)
    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert ">Organization<" not in html


def test_end_user_gets_403(authenticated_client):
    response = authenticated_client.get(BOARD_URL)
    assert response.status_code == 403


def test_unauthenticated_redirects_to_login(client):
    response = client.get(BOARD_URL)
    assert response.status_code == 302
    assert "/login" in response.url or "/accounts/login" in response.url


# ─── Filters / search / status (4 tests) ──────────────────────────────


def test_search_filters_by_title_and_body(staff_authenticated_client, org_admin_user):
    create_suggestion(
        title="Dark mode please",
        body="Would love a night theme.",
        body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    create_suggestion(
        title="Export bug",
        body="CSV export is broken.",
        body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    # Title match
    r1 = staff_authenticated_client.get(BOARD_URL + "?q=dark")
    html1 = r1.content.decode("utf-8")
    assert "Dark mode please" in html1
    assert "Export bug" not in html1
    # Body match
    r2 = staff_authenticated_client.get(BOARD_URL + "?q=CSV")
    html2 = r2.content.decode("utf-8")
    assert "Export bug" in html2
    assert "Dark mode please" not in html2


def test_status_filter_open(
    staff_authenticated_client, suggestion, shipped_suggestion,
):
    response = staff_authenticated_client.get(BOARD_URL + "?status=open")
    html = response.content.decode("utf-8")
    assert suggestion.title in html
    assert shipped_suggestion.title not in html


def test_status_filter_shipped(
    staff_authenticated_client, suggestion, shipped_suggestion,
):
    response = staff_authenticated_client.get(BOARD_URL + "?status=shipped")
    html = response.content.decode("utf-8")
    assert shipped_suggestion.title in html
    assert suggestion.title not in html


def test_invalid_status_filter_ignored(
    staff_authenticated_client, suggestion, shipped_suggestion,
):
    response = staff_authenticated_client.get(BOARD_URL + "?status=garbage")
    assert response.status_code == 200
    html = response.content.decode("utf-8")
    # Both suggestions visible because invalid status falls back to "all"
    assert suggestion.title in html
    assert shipped_suggestion.title in html


# ─── Hide toggles (1 test, merged) ────────────────────────────────────


def test_hide_toggles_persist_in_user_model(
    staff_authenticated_client, staff_user,
):
    # hide_shipped: False -> True
    response = staff_authenticated_client.post(
        HIDE_TOGGLE_URL, {"field": "hide_shipped"},
    )
    assert response.status_code == 200
    staff_user.refresh_from_db()
    assert staff_user.hide_shipped is True

    # hide_shipped: True -> False
    response = staff_authenticated_client.post(
        HIDE_TOGGLE_URL, {"field": "hide_shipped"},
    )
    assert response.status_code == 200
    staff_user.refresh_from_db()
    assert staff_user.hide_shipped is False

    # hide_declined: False -> True
    response = staff_authenticated_client.post(
        HIDE_TOGGLE_URL, {"field": "hide_declined"},
    )
    assert response.status_code == 200
    staff_user.refresh_from_db()
    assert staff_user.hide_declined is True


# ─── Sorting (5 tests) ────────────────────────────────────────────────


def test_default_sort_by_vote_count_desc(
    staff_authenticated_client, org_admin_user, second_org_user, staff_user,
):
    a = create_suggestion(
        title="A_highvotes", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    b = create_suggestion(
        title="B_novotes", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    vote_on_suggestion(user_id=org_admin_user.id, suggestion_id=a.id)
    vote_on_suggestion(user_id=staff_user.id, suggestion_id=a.id)

    response = staff_authenticated_client.get(BOARD_URL)
    html = response.content.decode("utf-8")
    # A appears before B because A has more votes
    assert html.index("A_highvotes") < html.index("B_novotes")


def test_tiebreaker_created_at_desc_on_equal_votes(
    staff_authenticated_client, org_admin_user,
):
    # Both have 0 votes; newer should appear first
    first = create_suggestion(
        title="First_created", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    second = create_suggestion(
        title="Second_created", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    response = staff_authenticated_client.get(BOARD_URL)
    html = response.content.decode("utf-8")
    assert html.index("Second_created") < html.index("First_created")


def test_custom_sort_by_title_asc(
    staff_authenticated_client, org_admin_user,
):
    create_suggestion(
        title="Banana", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    create_suggestion(
        title="Apple", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    response = staff_authenticated_client.get(BOARD_URL + "?ordering=title")
    html = response.content.decode("utf-8")
    assert html.index("Apple") < html.index("Banana")


def test_sort_by_comment_count_desc(
    staff_authenticated_client, org_admin_user, staff_user,
):
    from tickets.repos.suggestion_comments_repo import create_comment

    a = create_suggestion(
        title="HasComment", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    b = create_suggestion(
        title="NoComment", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    create_comment(
        suggestion_id=a.id,
        author_id=staff_user.id,
        body="hi", body_rendered="",
    )
    response = staff_authenticated_client.get(BOARD_URL + "?ordering=-comment_count")
    html = response.content.decode("utf-8")
    assert html.index("HasComment") < html.index("NoComment")


def test_invalid_sort_falls_back_to_default(
    staff_authenticated_client, suggestion,
):
    response = staff_authenticated_client.get(BOARD_URL + "?ordering=garbage")
    assert response.status_code == 200


# ─── Pagination (1 test) ──────────────────────────────────────────────


def test_pagination_25_per_page(staff_authenticated_client, org_admin_user):
    _create_many_suggestions(org_admin_user, n=30, prefix="P")
    # Page 1: 25 rows
    r1 = staff_authenticated_client.get(BOARD_URL)
    html1 = r1.content.decode("utf-8")
    # Count occurrences of the P-prefix — each row shows twice (ref link + title link)
    page1_titles = [f"P{i:03d}" for i in range(30) if f"P{i:03d}" in html1]
    assert len(page1_titles) == 25
    # Page 2: 5 rows
    r2 = staff_authenticated_client.get(BOARD_URL + "?page=2")
    html2 = r2.content.decode("utf-8")
    page2_titles = [f"P{i:03d}" for i in range(30) if f"P{i:03d}" in html2]
    assert len(page2_titles) == 5


# ─── Anonymity (1 test) ───────────────────────────────────────────────


def test_anonymized_author_does_not_appear_in_HTML_for_org_admin(
    org_admin_authenticated_client, org_admin_user, second_org_admin_user,
):
    # Second org_admin views the board; they should NOT see the first
    # org_admin's identity anywhere in the HTML.
    create_suggestion(
        title="Anonymity test suggestion",
        body="body",
        body_rendered="",
        author_id=second_org_admin_user.id,
        author_organization_id=second_org_admin_user.organization_id,
    )
    # The viewer is org_admin_user; the author is second_org_admin_user
    response = org_admin_authenticated_client.get(BOARD_URL)
    html = response.content.decode("utf-8")
    assert "Anonymity test suggestion" in html
    # Author identity scrubbed
    assert second_org_admin_user.email not in html
    assert second_org_admin_user.full_name not in html
    assert second_org_admin_user.organization.name not in html


# ─── My Vote pill (3 tests) ───────────────────────────────────────────


def test_my_vote_pill_unused_when_no_vote(
    staff_authenticated_client, suggestion,
):
    response = staff_authenticated_client.get(BOARD_URL)
    html = response.content.decode("utf-8")
    assert "My Vote:" in html
    assert "Unused" in html


def test_my_vote_pill_links_to_voted_suggestion_when_vote_exists(
    org_admin_authenticated_client, org_admin_user, suggestion,
):
    vote_on_suggestion(user_id=org_admin_user.id, suggestion_id=suggestion.id)
    response = org_admin_authenticated_client.get(BOARD_URL)
    html = response.content.decode("utf-8")
    assert f"/tickets/suggestions/{suggestion.reference_number}/" in html
    assert "Unused" not in html


def test_empty_state_shows_when_no_suggestions(staff_authenticated_client):
    response = staff_authenticated_client.get(BOARD_URL)
    html = response.content.decode("utf-8")
    assert "No suggestions yet." in html


# ─── Context processor (1 merged 3-way test) ──────────────────────────


def test_context_processor_can_access_suggestions(
    client, staff_user, org_admin_user, user, suggestion,
):
    """Three-way check on can_access_suggestions context flag.

    Uses explicit client.force_login() rather than the *_authenticated_client
    fixtures because pytest-django provides ONE client per test — those
    fixtures would race on force_login and the last one would win silently.
    """
    # Staff: can_access_suggestions = True (implied by successful board fetch)
    client.force_login(staff_user)
    r1 = client.get(BOARD_URL)
    assert r1.status_code == 200

    # Org admin: can_access_suggestions = True
    client.force_login(org_admin_user)
    r2 = client.get(BOARD_URL)
    assert r2.status_code == 200

    # End user: can_access_suggestions = False → 403 on board
    client.force_login(user)
    r3 = client.get(BOARD_URL)
    assert r3.status_code == 403

    # End user can access ticket_list; the context should have
    # can_access_suggestions=False so the nav button is NOT rendered
    r4 = client.get(TICKET_LIST_URL)
    assert r4.status_code == 200
    html = r4.content.decode("utf-8")
    assert "/tickets/suggestions/" not in html


# ─── Portal shell nav button (4 tests) ────────────────────────────────


def test_portal_shell_nav_button_visible_for_staff(
    staff_authenticated_client, suggestion,
):
    response = staff_authenticated_client.get(BOARD_URL)
    html = response.content.decode("utf-8")
    assert 'href="/tickets/suggestions/"' in html


def test_portal_shell_nav_button_visible_for_org_admin(
    org_admin_authenticated_client, suggestion,
):
    response = org_admin_authenticated_client.get(BOARD_URL)
    html = response.content.decode("utf-8")
    assert 'href="/tickets/suggestions/"' in html


def test_portal_shell_nav_button_hidden_for_end_user(authenticated_client):
    # Render /tickets/ (end_user can access), verify nav button NOT rendered
    response = authenticated_client.get(TICKET_LIST_URL)
    assert response.status_code == 200
    html = response.content.decode("utf-8")
    assert 'href="/tickets/suggestions/"' not in html


def test_portal_shell_nav_button_has_target_blank_and_rel_noopener(
    staff_authenticated_client, suggestion,
):
    response = staff_authenticated_client.get(BOARD_URL)
    html = response.content.decode("utf-8")
    assert 'target="_blank"' in html
    assert 'rel="noopener noreferrer"' in html
    # Confirm these attributes are on the suggestions link specifically
    idx = html.find('href="/tickets/suggestions/"')
    assert idx != -1
    nearby = html[idx:idx + 300]
    assert 'target="_blank"' in nearby
    assert 'rel="noopener noreferrer"' in nearby


# ─── New Suggestion CTA (regression guard) ─────────────────────────────


def _new_suggestion_cta_anchor(html: str) -> str:
    """Return the anchor element containing the '+ New Suggestion' label."""
    idx = html.find("+ New Suggestion")
    assert idx != -1, "+ New Suggestion label missing from board page"
    anchor_start = html.rfind("<a", 0, idx)
    anchor_end = html.find("</a>", idx) + len("</a>")
    assert anchor_start != -1 and anchor_end != -1
    return html[anchor_start:anchor_end]


def test_new_suggestion_cta_has_real_href_for_staff(staff_authenticated_client):
    """Regression guard: the '+ New Suggestion' CTA must be clickable.

    The Phase 2 stub used href="#" + pointer-events-none as a placeholder for
    Phase 3's real create view. If this test fails, the CTA has regressed
    back to the stub state and the primary user action of the feature is
    broken.
    """
    r = staff_authenticated_client.get(BOARD_URL)
    assert r.status_code == 200
    anchor = _new_suggestion_cta_anchor(r.content.decode("utf-8"))
    assert 'href="/tickets/suggestions/new/"' in anchor
    assert 'href="#"' not in anchor
    assert "pointer-events-none" not in anchor
    assert 'aria-disabled="true"' not in anchor


def test_new_suggestion_cta_has_real_href_for_org_admin(org_admin_authenticated_client):
    """Same guard for org_admin viewers — they can also create suggestions."""
    r = org_admin_authenticated_client.get(BOARD_URL)
    assert r.status_code == 200
    anchor = _new_suggestion_cta_anchor(r.content.decode("utf-8"))
    assert 'href="/tickets/suggestions/new/"' in anchor
    assert 'href="#"' not in anchor
    assert "pointer-events-none" not in anchor
    assert 'aria-disabled="true"' not in anchor
