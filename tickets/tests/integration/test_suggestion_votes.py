"""Integration tests for tickets.repos.suggestion_votes_repo."""

import pytest
from django.db import IntegrityError

from tickets.models import SuggestionEvent, SuggestionVote
from tickets.repos.suggestion_votes_repo import (
    VoteNotAllowedError,
    count_votes,
    get_user_vote_suggestion_id,
    get_vote_counts_map,
    get_voters,
    remove_vote,
    vote_on_suggestion,
)
from tickets.repos.suggestions_repo import create_suggestion
from tickets.types.repo_dto import SuggestionDetail, SuggestionSummary

pytestmark = pytest.mark.django_db


def test_vote_on_open_suggestion(suggestion, org_admin_user):
    info = vote_on_suggestion(
        user_id=org_admin_user.id, suggestion_id=suggestion.id,
    )
    assert info is not None
    assert info.suggestion_id == suggestion.id
    assert info.user_id == org_admin_user.id


def test_vote_on_non_open_raises_VoteNotAllowedError(
    shipped_suggestion, org_admin_user,
):
    with pytest.raises(VoteNotAllowedError):
        vote_on_suggestion(
            user_id=org_admin_user.id, suggestion_id=shipped_suggestion.id,
        )


def test_vote_moves_atomically_and_logs_event(db, org_admin_user):
    a = create_suggestion(
        title="A", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    b = create_suggestion(
        title="B", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    # Vote on A
    vote_on_suggestion(user_id=org_admin_user.id, suggestion_id=a.id)
    # Move vote to B
    info = vote_on_suggestion(user_id=org_admin_user.id, suggestion_id=b.id)
    assert info is not None
    assert info.suggestion_id == b.id
    # Exactly one vote total for this user
    assert SuggestionVote.objects.filter(user_id=org_admin_user.id).count() == 1
    assert SuggestionVote.objects.filter(suggestion_id=a.id).count() == 0
    # Per Phase 3 §7.1 reorder: VOTE_MOVED is logged on the OLD suggestion (a),
    # VOTED is logged on the NEW suggestion (b) with old_value pointing back at a.
    moved_event = SuggestionEvent.objects.get(
        suggestion_id=a.id, action="vote_moved",
    )
    assert moved_event.new_value == str(b.id)
    assert moved_event.old_value == str(a.id)
    voted_event = SuggestionEvent.objects.get(
        suggestion_id=b.id, action="voted", old_value=str(a.id),
    )
    assert voted_event.metadata["moved_from_suggestion_id"] == str(a.id)


def test_user_unique_constraint_on_single_user_id(
    db, org_admin_user, second_org_user,
):
    a = create_suggestion(
        title="A", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    b = create_suggestion(
        title="B", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    SuggestionVote.objects.create(user_id=org_admin_user.id, suggestion_id=a.id)
    # Second direct insert on different suggestion same user → IntegrityError
    with pytest.raises(IntegrityError):
        SuggestionVote.objects.create(
            user_id=org_admin_user.id, suggestion_id=b.id,
        )


def test_click_vote_twice_toggles_off(suggestion, org_admin_user):
    vote_on_suggestion(user_id=org_admin_user.id, suggestion_id=suggestion.id)
    result = vote_on_suggestion(
        user_id=org_admin_user.id, suggestion_id=suggestion.id,
    )
    assert result is None
    assert SuggestionVote.objects.filter(
        user_id=org_admin_user.id,
    ).count() == 0
    # Unvoted event logged
    assert SuggestionEvent.objects.filter(
        suggestion_id=suggestion.id, action="unvoted",
    ).exists()


def test_count_votes_map_batch(
    db, org_admin_user, second_org_user, staff_user,
):
    a = create_suggestion(
        title="A", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    b = create_suggestion(
        title="B", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    c = create_suggestion(
        title="C", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    vote_on_suggestion(user_id=org_admin_user.id, suggestion_id=a.id)
    vote_on_suggestion(user_id=second_org_user.id, suggestion_id=a.id)
    vote_on_suggestion(user_id=staff_user.id, suggestion_id=b.id)
    counts = get_vote_counts_map([a.id, b.id, c.id])
    assert counts.get(a.id) == 2
    assert counts.get(b.id) == 1
    assert counts.get(c.id, 0) == 0


def test_get_voters_returns_user_ids(suggestion_with_votes):
    voters = get_voters(suggestion_with_votes.id)
    assert len(voters) == 3
    # All values are UUIDs (or UUID-compatible strings)
    assert all(v is not None for v in voters)


def test_anonymity_voter_identities_never_exposed_via_dto():
    """Structural test: the DTO classes have NO field exposing voter identities."""
    detail_fields = set(SuggestionDetail.model_fields.keys())
    summary_fields = set(SuggestionSummary.model_fields.keys())
    forbidden = {"voter_ids", "voter_names", "voters", "voter_user_ids"}
    assert detail_fields.isdisjoint(forbidden)
    assert summary_fields.isdisjoint(forbidden)


def test_get_user_vote_suggestion_id_returns_none_when_no_vote(org_admin_user):
    assert get_user_vote_suggestion_id(org_admin_user.id) is None
