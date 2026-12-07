"""
Comment repository — CRUD for the Comment model.

All ORM access is encapsulated here. Callers receive only Pydantic DTOs.
"""

from __future__ import annotations

import logging
from datetime import datetime
from uuid import UUID

from django.db import models as dj_models
from django.db import transaction
from django.db.models import Exists, Max, OuterRef
from django.utils import timezone

from tickets.models import Comment, CommentAttachment, CommentMention, CommentVersion, Ticket
from tickets.repos.errors import NotFoundError, StaleUpdateError
from tickets.repos.mappers import comment_attachment_to_dto, comment_to_detail, comment_version_to_detail
from tickets.types.repo_dto import CommentAttachmentInfo, CommentDetail, CommentVersionDetail

logger = logging.getLogger(__name__)

# Sentinel to distinguish "not provided" from None for optional parent_id
_SENTINEL = object()

# Shared select_related fields for all comment queries
_COMMENT_SELECT_RELATED = ("author", "parent", "parent__author")


def create_comment(
    *,
    ticket_id: UUID,
    author_id: UUID,
    body: str,
    body_rendered: str,
    comment_type: str = "public",
    parent_id: UUID | None = None,
    timeline_side: str | None = None,
) -> CommentDetail:
    """
    Create a comment on a ticket with atomic sequence number assignment.

    Public/on_behalf/resolution share the public sequence_number.
    Internal notes get a separate internal_sequence_number.

    Validates parent_id belongs to the same ticket. If parent_id does
    not exist on this ticket, it is cleared to None.
    Direct parent references are preserved (no root normalization).

    Threading constraints:
    - Internal notes cannot be replies (parent_id forced to None).
    - No comment can reply to an internal note (parent_id cleared).
    """
    with transaction.atomic():
        # Lock the Ticket row to serialize sequence number assignment.
        # This works even when there are zero comments (unlike locking
        # Comment rows which would be empty). The lock window is tiny
        # (just the INSERT). Ticket updates use optimistic locking
        # (StaleUpdateError), not select_for_update, so no deadlock risk.
        Ticket.objects.select_for_update().filter(pk=ticket_id).first()

        # Internal notes and stacktrace cannot be replies
        if comment_type in ("internal", "stacktrace"):
            parent_id = None

        # Validate parent_id exists on this ticket
        if parent_id is not None:
            parent_comment = Comment.objects.filter(
                pk=parent_id, ticket_id=ticket_id,
            ).only("id", "comment_type").first()
            if parent_comment is None:
                # Parent not found on this ticket — clear it
                parent_id = None
            elif parent_comment.comment_type in ("internal", "stacktrace"):
                # Cannot reply to an internal/stacktrace comment — clear it
                parent_id = None

        # Compute sequence numbers
        if comment_type in ("internal", "stacktrace"):
            sequence_number = 0  # internal/stacktrace don't use public sequence
            current_max = Comment.objects.filter(
                ticket_id=ticket_id,
                comment_type=comment_type,
            ).aggregate(max_seq=Max("internal_sequence_number"))["max_seq"]
            internal_sequence_number = (current_max or 0) + 1
        else:
            current_max = Comment.objects.filter(
                ticket_id=ticket_id,
            ).exclude(
                comment_type__in=["internal", "stacktrace"],
            ).aggregate(max_seq=Max("sequence_number"))["max_seq"]
            sequence_number = (current_max or 0) + 1
            internal_sequence_number = None

        comment = Comment.objects.create(
            ticket_id=ticket_id,
            author_id=author_id,
            body=body,
            body_rendered=body_rendered,
            comment_type=comment_type,
            parent_id=parent_id,
            sequence_number=sequence_number,
            internal_sequence_number=internal_sequence_number,
            timeline_side=timeline_side,
        )

    # Re-fetch with select_related for the mapper
    comment = (
        Comment.objects.select_related(*_COMMENT_SELECT_RELATED)
        .get(pk=comment.pk)
    )
    logger.info("Created comment %s on ticket %s", comment.pk, ticket_id)
    return comment_to_detail(comment)


def _compute_thread_root_ids(comments: list[Comment]) -> dict[UUID, UUID]:
    """Compute thread_root_id for each comment by walking parent chains.

    Returns a dict mapping comment.id -> thread_root_id.
    Root comments (parent_id=None) map to their own id.
    Replies map to the root of their thread.

    This is O(n) after building a lookup dict, avoiding N+1 queries.
    """
    # Build lookup: comment_id -> (parent_id, comment_obj)
    lookup: dict[UUID, tuple[UUID | None, Comment]] = {}
    for c in comments:
        lookup[c.id] = (c.parent_id, c)

    # Cache computed roots to avoid re-walking same chains
    root_cache: dict[UUID, UUID] = {}

    def find_root(comment_id: UUID) -> UUID:
        """Walk up parent chain to find root (parent_id=None)."""
        if comment_id in root_cache:
            return root_cache[comment_id]

        visited = set()  # Cycle detection (shouldn't happen, but safety)
        current_id = comment_id
        path = [current_id]  # Track path for caching intermediate nodes

        while current_id not in visited:
            visited.add(current_id)
            parent_id, _ = lookup.get(current_id, (None, None))
            if parent_id is None:
                # This is a root comment
                root_id = current_id
                # Cache all nodes in path to this root
                for node_id in path:
                    root_cache[node_id] = root_id
                return root_id
            path.append(parent_id)
            current_id = parent_id

        # Cycle detected (shouldn't happen with valid data)
        # Return the first node in cycle as root
        root_id = path[0]
        for node_id in path:
            root_cache[node_id] = root_id
        return root_id

    result = {}
    for c in comments:
        if c.parent_id is None:
            # Root comment: thread_root_id is itself
            result[c.id] = c.id
        else:
            result[c.id] = find_root(c.id)

    return result


def list_comments(
    ticket_id: UUID,
    *,
    include_internal: bool = False,
    include_stacktrace: bool = False,
    search: str | None = None,
) -> list[CommentDetail]:
    """List all comments for a ticket, ordered chronologically.

    If search is provided, filters to comments whose body matches (icontains).
    Computes thread_root_id for each comment by walking parent chains.
    """
    qs = (
        Comment.objects.filter(ticket_id=ticket_id)
        .select_related(*_COMMENT_SELECT_RELATED)
        .annotate(
            _has_versions=Exists(
                CommentVersion.objects.filter(comment_id=OuterRef("pk"))
            )
        )
    )
    if not include_internal:
        qs = qs.exclude(comment_type="internal")
    if not include_stacktrace:
        qs = qs.exclude(comment_type="stacktrace")
    if search:
        qs = qs.filter(body__icontains=search)
    qs = qs.order_by("created_at")
    comments = list(qs)

    # Compute thread_root_id for each comment
    root_map = _compute_thread_root_ids(comments)

    return [comment_to_detail(c, thread_root_id=root_map.get(c.id)) for c in comments]


def count_comments_since(
    ticket_id: UUID,
    *,
    since: datetime,
    include_internal: bool = False,
    include_stacktrace: bool = False,
) -> int:
    """Count comments on a ticket created after `since`."""
    qs = Comment.objects.filter(
        ticket_id=ticket_id,
        created_at__gt=since,
    )
    if not include_internal:
        qs = qs.exclude(comment_type="internal")
    if not include_stacktrace:
        qs = qs.exclude(comment_type="stacktrace")
    return qs.count()


def get_comment(comment_id: UUID) -> CommentDetail:
    """Get a single comment by ID. Raises NotFoundError if missing."""
    try:
        comment = (
            Comment.objects.select_related(*_COMMENT_SELECT_RELATED)
            .annotate(
                _has_versions=Exists(
                    CommentVersion.objects.filter(comment_id=OuterRef("pk"))
                )
            )
            .get(pk=comment_id)
        )
    except Comment.DoesNotExist:
        raise NotFoundError("Comment", str(comment_id))
    return comment_to_detail(comment)


def list_thread(
    root_id: UUID,
    *,
    include_internal: bool = False,
    include_stacktrace: bool = False,
) -> list[CommentDetail]:
    """Return root comment + ALL descendants (replies, replies-to-replies, etc.).

    Uses recursive traversal to fetch the entire thread tree.
    Comments are returned chronologically.
    """
    # First, verify the root exists and get its ticket_id
    try:
        root = Comment.objects.filter(pk=root_id).only("id", "ticket_id", "parent_id").get()
    except Comment.DoesNotExist:
        return []

    # If root_id is not actually a root (has parent), find the real root
    actual_root_id = root.id
    if root.parent_id is not None:
        # Walk up to find the actual root
        current = root
        while current.parent_id is not None:
            parent = Comment.objects.filter(pk=current.parent_id).only("id", "parent_id").first()
            if parent is None:
                break
            current = parent
        actual_root_id = current.id

    # Fetch ALL comments for the ticket, then filter to thread members
    # This is more efficient than recursive CTE for typical thread depths
    qs = (
        Comment.objects.filter(ticket_id=root.ticket_id)
        .select_related(*_COMMENT_SELECT_RELATED)
        .annotate(
            _has_versions=Exists(
                CommentVersion.objects.filter(comment_id=OuterRef("pk"))
            )
        )
    )
    if not include_internal:
        qs = qs.exclude(comment_type="internal")
    if not include_stacktrace:
        qs = qs.exclude(comment_type="stacktrace")
    qs = qs.order_by("created_at")
    all_comments = list(qs)

    # Compute thread_root_id for each comment
    root_map = _compute_thread_root_ids(all_comments)

    # Filter to only comments belonging to this thread
    thread_comments = [c for c in all_comments if root_map.get(c.id) == actual_root_id]

    return [comment_to_detail(c, thread_root_id=actual_root_id) for c in thread_comments]


def create_mentions(comment_id: UUID, user_ids: list[UUID]) -> int:
    """
    Bulk-create CommentMention rows for a comment.

    Uses ignore_conflicts to silently skip duplicate mentions.
    Returns the number of mentions actually created.
    """
    if not user_ids:
        return 0

    mentions = [
        CommentMention(comment_id=comment_id, mentioned_user_id=uid)
        for uid in user_ids
    ]
    created = CommentMention.objects.bulk_create(mentions, ignore_conflicts=True)
    count = len(created)
    logger.info("Created %d mention(s) for comment %s", count, comment_id)
    return count


def edit_comment(
    comment_id: UUID,
    new_body: str,
    new_body_rendered: str,
    editor_id: UUID,
    *,
    new_parent_id: object = _SENTINEL,
    expected_updated_at: datetime | None = None,
) -> CommentDetail:
    """
    Edit a comment's body (and optionally its parent for retroactive threading).

    Creates a CommentVersion with the CURRENT body BEFORE updating.
    Uses select_for_update for concurrency safety.
    Raises NotFoundError if the comment does not exist.
    Raises StaleUpdateError if expected_updated_at does not match.
    """
    with transaction.atomic():
        try:
            comment = (
                Comment.objects.select_for_update()
                .get(pk=comment_id)
            )
        except Comment.DoesNotExist:
            raise NotFoundError("Comment", str(comment_id))

        # Optimistic locking check
        if expected_updated_at is not None and comment.updated_at != expected_updated_at:
            raise StaleUpdateError(
                "This comment was modified by another user. Please refresh and try again."
            )

        # Compute next version number
        current_max = CommentVersion.objects.filter(
            comment_id=comment_id,
        ).aggregate(max_v=Max("version_number"))["max_v"]
        next_version = (current_max or 0) + 1

        # Create version snapshot BEFORE updating
        CommentVersion.objects.create(
            comment_id=comment_id,
            version_number=next_version,
            body=comment.body,
            edited_by_id=editor_id,
        )

        # Update the comment body
        comment.body = new_body
        comment.body_rendered = new_body_rendered

        # Retroactive parent_id change
        if new_parent_id is not _SENTINEL:
            if new_parent_id is None:
                comment.parent_id = None
            else:
                # Validate parent exists on this ticket
                parent_comment = Comment.objects.filter(
                    pk=new_parent_id, ticket_id=comment.ticket_id,
                ).only("id").first()
                if parent_comment is None:
                    comment.parent_id = None
                else:
                    comment.parent_id = new_parent_id

        comment.save(update_fields=["body", "body_rendered", "parent_id", "updated_at"])

    # Re-fetch with select_related + _has_versions annotation
    comment = (
        Comment.objects.select_related(*_COMMENT_SELECT_RELATED)
        .annotate(
            _has_versions=Exists(
                CommentVersion.objects.filter(comment_id=OuterRef("pk"))
            )
        )
        .get(pk=comment_id)
    )
    logger.info("Edited comment %s (version %d)", comment_id, next_version)
    return comment_to_detail(comment)


def soft_delete_comment(
    comment_id: UUID,
    *,
    deleter_id: UUID,
    deleter_role: str,
) -> None:
    """
    Soft-delete a comment: set is_deleted, deleted_by, deleted_by_role, deleted_at.

    Raises NotFoundError if the comment does not exist.
    """
    try:
        comment = Comment.objects.get(pk=comment_id)
    except Comment.DoesNotExist:
        raise NotFoundError("Comment", str(comment_id))

    comment.is_deleted = True
    comment.deleted_by_id = deleter_id
    comment.deleted_by_role = deleter_role
    comment.deleted_at = timezone.now()
    comment.save(update_fields=[
        "is_deleted", "deleted_by_id", "deleted_by_role", "deleted_at", "updated_at",
    ])
    logger.info("Soft-deleted comment %s by %s (role=%s)", comment_id, deleter_id, deleter_role)


def hard_delete_comment(comment_id: UUID) -> None:
    """
    Hard-delete a comment: remove the row entirely (CASCADE handles versions, mentions).

    Raises NotFoundError if the comment does not exist.
    """
    try:
        comment = Comment.objects.get(pk=comment_id)
    except Comment.DoesNotExist:
        raise NotFoundError("Comment", str(comment_id))

    comment.delete()
    logger.info("Hard-deleted comment %s", comment_id)


def list_comment_versions(comment_id: UUID) -> list[CommentVersionDetail]:
    """List all version snapshots for a comment, ordered by version number."""
    qs = (
        CommentVersion.objects.filter(comment_id=comment_id)
        .select_related("edited_by")
        .order_by("version_number")
    )
    return [comment_version_to_detail(v) for v in qs]


# ── Comment Attachment CRUD ─────────────────────────────────────────


def create_comment_attachment(
    *,
    comment_id: UUID,
    file_key: str,
    filename: str,
    content_type: str,
    size_bytes: int,
) -> CommentAttachmentInfo:
    """Create a CommentAttachment record. Returns the DTO."""
    att = CommentAttachment.objects.create(
        comment_id=comment_id,
        file_key=file_key,
        filename=filename,
        content_type=content_type,
        size_bytes=size_bytes,
    )
    # Re-fetch with select_related for the mapper
    att = (
        CommentAttachment.objects.select_related("comment", "comment__author")
        .get(pk=att.pk)
    )
    logger.info("Created comment attachment %s on comment %s", att.pk, comment_id)
    return comment_attachment_to_dto(att)


def list_comment_attachments(comment_id: UUID) -> list[CommentAttachmentInfo]:
    """List all attachments for a single comment."""
    qs = (
        CommentAttachment.objects.filter(comment_id=comment_id)
        .select_related("comment", "comment__author")
        .order_by("created_at")
    )
    return [comment_attachment_to_dto(a) for a in qs]


def list_all_ticket_comment_attachments(
    ticket_id: UUID,
    *,
    include_internal: bool = False,
    include_stacktrace: bool = False,
) -> list[CommentAttachmentInfo]:
    """
    List all comment attachments across a ticket, ordered by created_at.

    When include_internal is False, excludes attachments on internal note comments.
    """
    qs = (
        CommentAttachment.objects.filter(comment__ticket_id=ticket_id)
        .select_related("comment", "comment__author")
    )
    if not include_internal:
        qs = qs.exclude(comment__comment_type="internal")
    if not include_stacktrace:
        qs = qs.exclude(comment__comment_type="stacktrace")
    qs = qs.order_by("created_at")
    return [comment_attachment_to_dto(a) for a in qs]


def get_comment_attachment(attachment_id: UUID) -> CommentAttachmentInfo:
    """Get a single comment attachment by ID. Raises NotFoundError if missing."""
    try:
        att = (
            CommentAttachment.objects.select_related("comment", "comment__author")
            .get(pk=attachment_id)
        )
    except CommentAttachment.DoesNotExist:
        raise NotFoundError("CommentAttachment", str(attachment_id))
    return comment_attachment_to_dto(att)


def get_last_timeline_side(ticket_id: UUID, user_id: UUID) -> str | None:
    """Return the user's most recent timeline_side choice on this ticket, or None."""
    return (
        Comment.objects
        .filter(ticket_id=ticket_id, author_id=user_id, timeline_side__isnull=False)
        .order_by("-created_at")
        .values_list("timeline_side", flat=True)
        .first()
    )
