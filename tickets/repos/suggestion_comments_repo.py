"""
SuggestionComment repository — CRUD for suggestion discussion threads.

Parallels comments_repo but operates on SuggestionComment. Sequence numbers
are serialized via select_for_update on the parent Suggestion row.
"""

from __future__ import annotations

import logging
from uuid import UUID

from django.db import transaction
from django.db.models import Count, Exists, Max, OuterRef
from django.utils import timezone

from tickets.constants.suggestion_events import SuggestionEventAction
from tickets.models import (
    Suggestion,
    SuggestionComment,
    SuggestionCommentVersion,
    SuggestionEvent,
)
from tickets.repos.errors import NotFoundError
from tickets.repos.mappers import suggestion_comment_to_detail
from tickets.types.repo_dto import SuggestionCommentDetail

logger = logging.getLogger(__name__)

_COMMENT_SELECT_RELATED = (
    "author",
    "author__organization",
    "parent",
    "parent__author",
)


def _with_version_annotation():
    """Queryset builder that adds the _has_versions annotation for is_edited."""
    return SuggestionComment.objects.select_related(
        *_COMMENT_SELECT_RELATED
    ).annotate(
        _has_versions=Exists(
            SuggestionCommentVersion.objects.filter(comment=OuterRef("pk")),
        ),
    )


def create_comment(
    *,
    suggestion_id: UUID,
    author_id: UUID,
    body: str,
    body_rendered: str,
    parent_id: UUID | None = None,
    timeline_side: str | None = None,
) -> SuggestionCommentDetail:
    """Create a comment on a suggestion with atomic sequence number assignment."""
    with transaction.atomic():
        # Lock the parent Suggestion row to serialize sequence numbering.
        Suggestion.objects.select_for_update().filter(pk=suggestion_id).first()

        if parent_id is not None:
            parent_exists = SuggestionComment.objects.filter(
                pk=parent_id,
                suggestion_id=suggestion_id,
            ).exists()
            if not parent_exists:
                parent_id = None

        current_max = SuggestionComment.objects.filter(
            suggestion_id=suggestion_id,
        ).aggregate(max_seq=Max("sequence_number"))["max_seq"]
        sequence_number = (current_max or 0) + 1

        comment = SuggestionComment.objects.create(
            suggestion_id=suggestion_id,
            author_id=author_id,
            body=body,
            body_rendered=body_rendered,
            parent_id=parent_id,
            sequence_number=sequence_number,
            timeline_side=timeline_side,
        )

        SuggestionEvent.objects.create(
            suggestion_id=suggestion_id,
            actor_id=author_id,
            action=SuggestionEventAction.COMMENT_ADDED,
            metadata={
                "comment_id": str(comment.id),
                "sequence_number": sequence_number,
            },
        )

    fresh = _with_version_annotation().get(pk=comment.id)
    return suggestion_comment_to_detail(
        fresh, viewer_role="admin", viewer_user_id=author_id,
    )


def edit_comment(
    comment_id: UUID,
    *,
    new_body: str,
    new_body_rendered: str,
    editor_id: UUID,
) -> SuggestionCommentDetail:
    """Edit a comment's body, snapshot the OLD body into a version row, log event."""
    with transaction.atomic():
        try:
            comment = (
                SuggestionComment.objects
                .select_for_update()
                .get(pk=comment_id)
            )
        except SuggestionComment.DoesNotExist as exc:
            raise NotFoundError("SuggestionComment", str(comment_id)) from exc

        current_max = (
            SuggestionCommentVersion.objects
            .filter(comment_id=comment_id)
            .aggregate(max_v=Max("version_number"))["max_v"]
        )
        next_version = (current_max or 0) + 1

        SuggestionCommentVersion.objects.create(
            comment_id=comment_id,
            version_number=next_version,
            body=comment.body,
            edited_by_id=editor_id,
        )

        comment.body = new_body
        comment.body_rendered = new_body_rendered
        comment.save(update_fields=["body", "body_rendered", "updated_at"])

        SuggestionEvent.objects.create(
            suggestion_id=comment.suggestion_id,
            actor_id=editor_id,
            action=SuggestionEventAction.COMMENT_EDITED,
            metadata={
                "comment_id": str(comment_id),
                "version_number": next_version,
            },
        )

    fresh = _with_version_annotation().get(pk=comment_id)
    return suggestion_comment_to_detail(
        fresh, viewer_role="admin", viewer_user_id=editor_id,
    )


def soft_delete_comment(
    comment_id: UUID,
    *,
    deleter_id: UUID,
    deleter_role: str,
) -> None:
    """Mark a comment soft-deleted; its thread children remain attached."""
    with transaction.atomic():
        try:
            comment = (
                SuggestionComment.objects
                .select_for_update()
                .get(pk=comment_id)
            )
        except SuggestionComment.DoesNotExist as exc:
            raise NotFoundError("SuggestionComment", str(comment_id)) from exc

        if comment.is_deleted:
            return

        comment.is_deleted = True
        comment.deleted_by_id = deleter_id
        comment.deleted_by_role = deleter_role
        comment.deleted_at = timezone.now()
        comment.save(update_fields=[
            "is_deleted",
            "deleted_by",
            "deleted_by_role",
            "deleted_at",
            "updated_at",
        ])

        SuggestionEvent.objects.create(
            suggestion_id=comment.suggestion_id,
            actor_id=deleter_id,
            action=SuggestionEventAction.COMMENT_DELETED,
            metadata={"comment_id": str(comment_id)},
        )


def list_comments(
    suggestion_id: UUID,
    *,
    viewer_role: str,
    viewer_user_id: UUID | None,
) -> list[SuggestionCommentDetail]:
    """Return all comments (including soft-deleted, flagged) for a suggestion."""
    rows = list(
        _with_version_annotation()
        .filter(suggestion_id=suggestion_id)
        .order_by("sequence_number")
    )
    return [
        suggestion_comment_to_detail(
            c, viewer_role=viewer_role, viewer_user_id=viewer_user_id,
        )
        for c in rows
    ]


def get_comment(
    comment_id: UUID,
    *,
    viewer_role: str,
    viewer_user_id: UUID | None,
) -> SuggestionCommentDetail:
    """Return a single comment DTO or raise NotFoundError."""
    try:
        comment = _with_version_annotation().get(pk=comment_id)
    except SuggestionComment.DoesNotExist as exc:
        raise NotFoundError("SuggestionComment", str(comment_id)) from exc
    return suggestion_comment_to_detail(
        comment, viewer_role=viewer_role, viewer_user_id=viewer_user_id,
    )


def count_comments(suggestion_id: UUID) -> int:
    """Count active (non-soft-deleted) comments on a suggestion."""
    return SuggestionComment.objects.filter(
        suggestion_id=suggestion_id,
        is_deleted=False,
    ).count()


def count_comments_map(suggestion_ids: list[UUID]) -> dict[UUID, int]:
    """Batch count of active comments per suggestion id."""
    if not suggestion_ids:
        return {}
    rows = (
        SuggestionComment.objects
        .filter(suggestion_id__in=suggestion_ids, is_deleted=False)
        .values("suggestion_id")
        .annotate(comment_count=Count("id"))
    )
    return {row["suggestion_id"]: row["comment_count"] for row in rows}


def get_commenters(suggestion_id: UUID) -> list[UUID]:
    """Return distinct user_ids of active (non-deleted, non-null author) commenters."""
    return list(
        SuggestionComment.objects
        .filter(suggestion_id=suggestion_id, is_deleted=False)
        .exclude(author_id__isnull=True)
        .values_list("author_id", flat=True)
        .distinct()
    )
