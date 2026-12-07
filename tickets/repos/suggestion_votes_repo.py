"""
Suggestion vote repository — implements one-vote-per-user invariant.

The unique constraint on SuggestionVote.user (fields=["user"] ALONE) enforces
the invariant at the database level. This repo layers transactional write logic
on top: status validation, vote moves, toggle-off semantics.
"""

from __future__ import annotations

import logging
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Count

from tickets.constants.suggestion_events import SuggestionEventAction
from tickets.models import Suggestion, SuggestionEvent, SuggestionVote
from tickets.repos.errors import NotFoundError, RepoError
from tickets.repos.mappers import suggestion_vote_to_info
from tickets.types.repo_dto import SuggestionVoteInfo

logger = logging.getLogger(__name__)


class VoteNotAllowedError(RepoError):
    """Raised when a vote action is disallowed (wrong status, permission)."""

    def __init__(self, message: str = "Vote not allowed"):
        super().__init__(message)


def vote_on_suggestion(
    *, user_id: UUID, suggestion_id: UUID,
) -> SuggestionVoteInfo | None:
    """Cast, move, or toggle off a user's vote.

    Order of operations matters:
      1. Lock target row.
      2. Reject if deleted.
      3. Check toggle-off FIRST (allowed on ANY status — idempotent unvote).
      4. Then check status for new-vote / vote-move (open only).
      5. Perform move + emit BOTH a VOTE_MOVED event on the OLD suggestion
         AND a VOTED event on the NEW suggestion, with full
         old_value/new_value/metadata fields populated for audit fidelity.

    Returns:
        SuggestionVoteInfo for the new vote, or None if this was a toggle-off.

    Raises:
        NotFoundError if the suggestion does not exist OR is soft-deleted.
        VoteNotAllowedError if a NEW vote / vote-move is attempted on a
        non-open suggestion.
    """
    with transaction.atomic():
        try:
            target = (
                Suggestion.objects
                .select_for_update()
                .get(pk=suggestion_id)
            )
        except Suggestion.DoesNotExist as exc:
            raise NotFoundError("Suggestion", str(suggestion_id)) from exc

        if target.is_deleted:
            raise NotFoundError("Suggestion", str(suggestion_id))

        existing = SuggestionVote.objects.filter(user_id=user_id).first()

        # STEP 1: Toggle-off FIRST — allowed on any status (idempotent unvote)
        if existing is not None and existing.suggestion_id == suggestion_id:
            existing.delete()
            SuggestionEvent.objects.create(
                suggestion_id=suggestion_id,
                actor_id=user_id,
                action=SuggestionEventAction.UNVOTED,
                old_value=str(suggestion_id),
            )
            return None

        # STEP 2: Creating a NEW vote (or moving) requires open status
        if target.status != "open":
            raise VoteNotAllowedError(
                f"Cannot vote on suggestion in status '{target.status}'"
            )

        old_suggestion_id: UUID | None = None
        if existing is not None:
            old_suggestion_id = existing.suggestion_id
            existing.delete()
            # VOTE_MOVED event on the OLD suggestion (audit "X moved away")
            SuggestionEvent.objects.create(
                suggestion_id=old_suggestion_id,
                actor_id=user_id,
                action=SuggestionEventAction.VOTE_MOVED,
                old_value=str(old_suggestion_id),
                new_value=str(suggestion_id),
            )

        try:
            new_vote = SuggestionVote.objects.create(
                user_id=user_id,
                suggestion_id=suggestion_id,
            )
        except IntegrityError as exc:
            raise VoteNotAllowedError("Vote already exists (race)") from exc

        # VOTED event on the NEW suggestion (with old_value if this was a move)
        SuggestionEvent.objects.create(
            suggestion_id=suggestion_id,
            actor_id=user_id,
            action=SuggestionEventAction.VOTED,
            new_value=str(suggestion_id),
            old_value=str(old_suggestion_id) if old_suggestion_id else "",
            metadata={
                "moved_from_suggestion_id": (
                    str(old_suggestion_id) if old_suggestion_id else None
                ),
            },
        )

        return suggestion_vote_to_info(new_vote)


def remove_vote(*, user_id: UUID) -> bool:
    """Remove the user's single global vote. Returns True if a vote was removed."""
    deleted_count, _ = SuggestionVote.objects.filter(user_id=user_id).delete()
    return deleted_count > 0


def get_user_vote_suggestion_id(user_id: UUID) -> UUID | None:
    """Return the suggestion_id that the user currently has a vote on, or None."""
    return (
        SuggestionVote.objects
        .filter(user_id=user_id)
        .values_list("suggestion_id", flat=True)
        .first()
    )


def count_votes(suggestion_id: UUID) -> int:
    """Return the number of votes on a single suggestion."""
    return SuggestionVote.objects.filter(suggestion_id=suggestion_id).count()


def get_vote_counts_map(suggestion_ids: list[UUID]) -> dict[UUID, int]:
    """Batch vote-count lookup for the board view."""
    if not suggestion_ids:
        return {}
    rows = (
        SuggestionVote.objects
        .filter(suggestion_id__in=suggestion_ids)
        .values("suggestion_id")
        .annotate(vote_count=Count("id"))
    )
    return {row["suggestion_id"]: row["vote_count"] for row in rows}


def get_voters(suggestion_id: UUID) -> list[UUID]:
    """Return the list of distinct user_ids that currently have a vote on this suggestion."""
    return list(
        SuggestionVote.objects
        .filter(suggestion_id=suggestion_id)
        .values_list("user_id", flat=True)
    )


def user_has_voted_for(user_id: UUID | None, suggestion_id: UUID) -> bool:
    """Return True if the user has a vote on this specific suggestion."""
    if user_id is None:
        return False
    return SuggestionVote.objects.filter(
        user_id=user_id,
        suggestion_id=suggestion_id,
    ).exists()
