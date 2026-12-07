"""Integration tests for the Suggestion detail view (Phase 3)."""

import pytest

from tickets.repos.suggestion_comments_repo import create_comment
from tickets.repos.suggestion_votes_repo import vote_on_suggestion
from tickets.repos.suggestions_repo import (
    create_suggestion,
    soft_delete_suggestion,
    transition_suggestion,
)

pytestmark = pytest.mark.django_db


def _detail_url(ref: int) -> str:
    return f"/tickets/suggestions/{ref}/"


def test_detail_view_staff_sees_full_data(
    staff_authenticated_client, suggestion, org_admin_user,
):
    r = staff_authenticated_client.get(_detail_url(suggestion.reference_number))
    assert r.status_code == 200
    html = r.content.decode("utf-8")
    assert suggestion.title in html
    assert "SG-" in html
    assert org_admin_user.full_name in html  # Author visible to staff


def test_detail_view_org_admin_sees_anonymized_author(
    org_admin_authenticated_client, second_org_admin_user, second_org,
):
    s = create_suggestion(
        title="Anonymity test",
        body="body",
        body_rendered="<p>body</p>",
        author_id=second_org_admin_user.id,
        author_organization_id=second_org_admin_user.organization_id,
    )
    r = org_admin_authenticated_client.get(_detail_url(s.reference_number))
    assert r.status_code == 200
    html = r.content.decode("utf-8")
    assert "Anonymity test" in html
    assert second_org_admin_user.email not in html
    assert second_org_admin_user.full_name not in html
    assert second_org.name not in html


def test_detail_view_404_on_nonexistent_ref(staff_authenticated_client):
    r = staff_authenticated_client.get(_detail_url(99_999_999))
    assert r.status_code == 404


def test_detail_view_end_user_403(authenticated_client, suggestion):
    r = authenticated_client.get(_detail_url(suggestion.reference_number))
    assert r.status_code == 403


def test_detail_view_unauthenticated_redirects_to_login(client, suggestion):
    r = client.get(_detail_url(suggestion.reference_number))
    assert r.status_code == 302


def test_detail_view_soft_deleted_returns_404_for_non_staff(
    org_admin_authenticated_client, suggestion, staff_user,
):
    soft_delete_suggestion(suggestion.id, actor_id=staff_user.id, actor_role="admin")
    r = org_admin_authenticated_client.get(_detail_url(suggestion.reference_number))
    assert r.status_code == 404


def test_detail_view_soft_deleted_visible_to_staff_with_banner(
    staff_authenticated_client, suggestion, staff_user,
):
    soft_delete_suggestion(suggestion.id, actor_id=staff_user.id, actor_role="admin")
    r = staff_authenticated_client.get(_detail_url(suggestion.reference_number))
    assert r.status_code == 200
    html = r.content.decode("utf-8")
    assert "soft-deleted" in html


def test_detail_view_edit_button_visibility_for_author(
    org_admin_authenticated_client, org_admin_user, staff_user,
):
    """Parametrized: edit button visible only when status=open AND no comments."""
    # Case 1: open, no comments → edit button shows
    s1 = create_suggestion(
        title="Editable", body="b", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    r1 = org_admin_authenticated_client.get(_detail_url(s1.reference_number))
    assert "Edit" in r1.content.decode("utf-8")

    # Case 2: open, with comment → edit button hidden
    s2 = create_suggestion(
        title="HasComment", body="b", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    create_comment(
        suggestion_id=s2.id, author_id=staff_user.id,
        body="hi", body_rendered="",
    )
    r2 = org_admin_authenticated_client.get(_detail_url(s2.reference_number))
    html2 = r2.content.decode("utf-8")
    # Edit button URL is absent when can_edit is False
    assert f"/tickets/suggestions/{s2.reference_number}/edit/" not in html2

    # Case 3: planning status → edit hidden
    s3 = create_suggestion(
        title="Planning", body="b", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    transition_suggestion(s3.id, new_status="planning", actor_id=staff_user.id)
    r3 = org_admin_authenticated_client.get(_detail_url(s3.reference_number))
    html3 = r3.content.decode("utf-8")
    assert f"/tickets/suggestions/{s3.reference_number}/edit/" not in html3


def test_detail_view_transition_controls_visibility_by_role(
    client, staff_user, org_admin_user, suggestion,
):
    # Staff sees transition controls
    client.force_login(staff_user)
    r1 = client.get(_detail_url(suggestion.reference_number))
    html1 = r1.content.decode("utf-8")
    assert "Transition to..." in html1

    # Org admin does NOT see transition controls
    client.force_login(org_admin_user)
    r2 = client.get(_detail_url(suggestion.reference_number))
    html2 = r2.content.decode("utf-8")
    assert "Transition to..." not in html2


def test_detail_view_vote_button_state(
    client, org_admin_user, suggestion, staff_user,
):
    """Parametrized: vote button reflects voted state and disables on non-open."""
    # Case 1: not voted, open → enabled with "0 votes" or just count visible
    client.force_login(org_admin_user)
    r1 = client.get(_detail_url(suggestion.reference_number))
    html1 = r1.content.decode("utf-8")
    assert "0 votes" in html1
    assert "disabled" not in html1.split("Suggestion Board")[0]  # button not disabled

    # Case 2: voted → button text shows "1 vote"
    vote_on_suggestion(user_id=org_admin_user.id, suggestion_id=suggestion.id)
    r2 = client.get(_detail_url(suggestion.reference_number))
    html2 = r2.content.decode("utf-8")
    assert "1 vote" in html2

    # Case 3: shipped → button disabled
    transition_suggestion(suggestion.id, new_status="planning", actor_id=staff_user.id)
    transition_suggestion(suggestion.id, new_status="in_progress", actor_id=staff_user.id)
    transition_suggestion(suggestion.id, new_status="shipped", actor_id=staff_user.id)
    r3 = client.get(_detail_url(suggestion.reference_number))
    html3 = r3.content.decode("utf-8")
    assert "disabled" in html3
