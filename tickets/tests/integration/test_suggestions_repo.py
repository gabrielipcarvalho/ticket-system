"""Integration tests for tickets.repos.suggestions_repo (DB-backed)."""

from unittest.mock import patch

import pytest
from django.db import IntegrityError

from tickets.models import (
    Suggestion,
    SuggestionComment,
    SuggestionEvent,
    SuggestionVote,
)
from tickets.repos.errors import NotFoundError
from tickets.repos.suggestion_comments_repo import create_comment as create_suggestion_comment
from tickets.repos.suggestion_votes_repo import vote_on_suggestion
from tickets.repos.suggestions_repo import (
    count_suggestions,
    create_suggestion,
    get_suggestion,
    get_suggestion_by_ref,
    list_suggestions,
    soft_delete_suggestion,
    transition_suggestion,
    update_suggestion,
)

pytestmark = pytest.mark.django_db


def test_create_suggestion_generates_ref_and_logs_event(org_admin_user):
    dto = create_suggestion(
        title="Sample",
        body="Body",
        body_rendered="<p>Body</p>",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    # 8-digit ref
    assert 10_000_000 <= dto.reference_number <= 99_999_999
    # Created event logged
    event = SuggestionEvent.objects.get(suggestion_id=dto.id, action="created")
    assert event.new_value == f"SG-{dto.reference_number:08d}"


def test_reference_number_collision_retries(org_admin_user):
    import tickets.repos.suggestions_repo as repo

    # Force the first call to return a known value, second to return fresh
    call_count = {"n": 0}
    real_randbelow = repo.secrets.randbelow

    def fake_randbelow(n):
        call_count["n"] += 1
        if call_count["n"] == 1:
            # Pre-seed a conflicting reference_number by creating one
            return 12_345_678 - 10_000_000  # -> 12_345_678 when offset is added
        return real_randbelow(n)

    # First create a suggestion with ref 12_345_678
    Suggestion.objects.create(
        reference_number=12_345_678,
        title="Placeholder",
        body="x",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )

    with patch.object(repo.secrets, "randbelow", side_effect=fake_randbelow):
        dto = create_suggestion(
            title="Sample",
            body="Body",
            body_rendered="",
            author_id=org_admin_user.id,
            author_organization_id=org_admin_user.organization_id,
        )

    assert dto.reference_number != 12_345_678
    assert call_count["n"] >= 2  # At least one retry happened


def test_reference_number_unique_constraint(org_admin_user):
    Suggestion.objects.create(
        reference_number=11_111_111,
        title="A",
        body="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    with pytest.raises(IntegrityError):
        Suggestion.objects.create(
            reference_number=11_111_111,
            title="B",
            body="",
            author_id=org_admin_user.id,
            author_organization_id=org_admin_user.organization_id,
        )


def test_get_suggestion_by_ref_staff_viewer_sees_author(
    suggestion, staff_user, org_admin_user,
):
    dto = get_suggestion_by_ref(
        suggestion.reference_number,
        viewer_role="staff",
        viewer_user_id=staff_user.id,
    )
    assert dto.author_id == org_admin_user.id
    assert dto.author_name != ""
    assert dto.author_organization_name != ""


def test_get_suggestion_by_ref_org_admin_viewer_anonymized(
    suggestion, second_org_admin_user,
):
    dto = get_suggestion_by_ref(
        suggestion.reference_number,
        viewer_role="end_user",
        viewer_user_id=second_org_admin_user.id,
    )
    assert dto.author_id is None
    assert dto.author_name == ""
    assert dto.author_organization_name == ""


def test_get_suggestion_404_on_missing():
    from uuid import uuid4
    with pytest.raises(NotFoundError):
        get_suggestion(uuid4(), viewer_role="admin", viewer_user_id=None)


def test_list_suggestions_default_order_by_votes_desc_with_tiebreaker(
    db, org_admin_user, second_org_user, staff_user,
):
    # Three suggestions: A has 2 votes, B has 0, C has 1. Newer C wins over A.
    a = create_suggestion(
        title="A", body="b1", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    b = create_suggestion(
        title="B", body="b2", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    c = create_suggestion(
        title="C", body="b3", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    vote_on_suggestion(user_id=org_admin_user.id, suggestion_id=a.id)
    vote_on_suggestion(user_id=second_org_user.id, suggestion_id=a.id)
    vote_on_suggestion(user_id=staff_user.id, suggestion_id=c.id)

    results = list_suggestions(
        viewer_role="admin", viewer_user_id=staff_user.id,
    )
    titles = [r.title for r in results if r.title in {"A", "B", "C"}]
    # Order: A (2) > C (1) > B (0)
    assert titles == ["A", "C", "B"]
    # count_suggestions should match list length (for same filters)
    assert count_suggestions(
        viewer_role="admin", viewer_user_id=staff_user.id,
    ) >= 3


def test_list_suggestions_with_hide_shipped_and_declined(
    db, org_admin_user, staff_user,
):
    a = create_suggestion(
        title="Will be shipped", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    b = create_suggestion(
        title="Will be declined", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    transition_suggestion(a.id, new_status="planning", actor_id=staff_user.id)
    transition_suggestion(a.id, new_status="in_progress", actor_id=staff_user.id)
    transition_suggestion(a.id, new_status="shipped", actor_id=staff_user.id)
    transition_suggestion(b.id, new_status="declined", actor_id=staff_user.id)

    results = list_suggestions(
        viewer_role="admin",
        viewer_user_id=None,
        hide_shipped=True,
        hide_declined=True,
    )
    titles = {r.title for r in results}
    assert "Will be shipped" not in titles
    assert "Will be declined" not in titles


def test_list_suggestions_search_in_title_and_body(db, org_admin_user):
    create_suggestion(
        title="Dark mode please",
        body="A pleasant night theme.",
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
    r1 = list_suggestions(viewer_role="admin", viewer_user_id=None, search="dark")
    assert any(r.title == "Dark mode please" for r in r1)
    # Body match
    r2 = list_suggestions(viewer_role="admin", viewer_user_id=None, search="CSV")
    assert any(r.title == "Export bug" for r in r2)


def test_soft_delete_suggestion_hides_from_list(suggestion, staff_user):
    soft_delete_suggestion(
        suggestion.id, actor_id=staff_user.id, actor_role="admin",
    )
    results = list_suggestions(viewer_role="admin", viewer_user_id=None)
    assert all(r.id != suggestion.id for r in results)
    # Also count_suggestions excludes it
    assert count_suggestions(viewer_role="admin", viewer_user_id=None) == 0


def test_update_suggestion_allowlist_enforced(suggestion):
    with pytest.raises(ValueError):
        update_suggestion(suggestion.id, {"is_deleted": True})
    with pytest.raises(ValueError):
        update_suggestion(suggestion.id, {"author_id": suggestion.author_id})


def test_update_suggestion_status_does_not_clear_votes(
    suggestion_with_votes, org_admin_user,
):
    """Contract: update_suggestion with status key does NOT clear votes.

    Callers must use transition_suggestion for vote clearing. This test pins
    the current behavior so a future 'convenience' vote-clear side effect
    would be caught.
    """
    assert SuggestionVote.objects.filter(
        suggestion_id=suggestion_with_votes.id,
    ).count() == 3
    # Direct status update, bypassing transition_suggestion
    update_suggestion(suggestion_with_votes.id, {"status": "planning"})
    # Votes still intact
    assert SuggestionVote.objects.filter(
        suggestion_id=suggestion_with_votes.id,
    ).count() == 3


def test_transition_suggestion_clears_votes_and_snapshots_metadata_on_leaving_open(
    suggestion_with_votes, staff_user,
):
    transition_suggestion(
        suggestion_with_votes.id, new_status="planning", actor_id=staff_user.id,
    )
    # Votes cleared
    assert SuggestionVote.objects.filter(
        suggestion_id=suggestion_with_votes.id,
    ).count() == 0
    # Event metadata has the snapshot
    event = SuggestionEvent.objects.get(
        suggestion_id=suggestion_with_votes.id, action="status_changed",
    )
    assert event.metadata["vote_count_before_clear"] == 3
    assert len(event.metadata["voter_user_ids"]) == 3


def test_transition_suggestion_does_not_clear_on_non_open_transition(
    suggestion, staff_user, org_admin_user,
):
    # Move to planning first (valid). No votes there anyway, so cleared=0.
    transition_suggestion(
        suggestion.id, new_status="planning", actor_id=staff_user.id,
    )
    # Manually create a "vote-like" SuggestionVote row bypassing repo to test
    # that planning -> in_progress does not delete the row.
    # (Production code blocks voting on non-open, but we're testing the repo
    # invariant that transitions between non-open states leave votes alone.)
    SuggestionVote.objects.create(
        user_id=org_admin_user.id,
        suggestion_id=suggestion.id,
    )
    transition_suggestion(
        suggestion.id, new_status="in_progress", actor_id=staff_user.id,
    )
    # The vote we inserted should still be there
    assert SuggestionVote.objects.filter(
        suggestion_id=suggestion.id,
    ).count() == 1


def test_transition_suggestion_excludes_null_authors_from_commenter_snapshot(
    suggestion, staff_user, org_admin_user,
):
    c = create_suggestion_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="hi", body_rendered="",
    )
    # NULL the author_id via direct ORM (simulates user deletion cascade)
    SuggestionComment.objects.filter(pk=c.id).update(author_id=None)

    transition_suggestion(
        suggestion.id, new_status="planning", actor_id=staff_user.id,
    )

    event = SuggestionEvent.objects.get(
        suggestion_id=suggestion.id, action="status_changed",
    )
    # Null-author commenter excluded from snapshot
    assert event.metadata["commenter_user_ids"] == []
