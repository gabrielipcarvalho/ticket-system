"""
SuggestionCommentAttachment repository — CRUD for comment attachment metadata.

File I/O (upload/download) is handled by the storage adapter.
This repo only manages the database rows that track attachment metadata.
"""

from __future__ import annotations

import logging
from uuid import UUID

from tickets.models import SuggestionCommentAttachment
from tickets.repos.errors import NotFoundError
from tickets.repos.mappers import suggestion_comment_attachment_to_info
from tickets.types.repo_dto import SuggestionCommentAttachmentInfo

logger = logging.getLogger(__name__)


def create_attachment(
    *,
    comment_id: UUID,
    filename: str,
    content_type: str,
    file_key: str,
    size_bytes: int,
) -> SuggestionCommentAttachmentInfo:
    """Create a SuggestionCommentAttachment metadata row. Returns DTO."""
    attachment = SuggestionCommentAttachment.objects.create(
        comment_id=comment_id,
        filename=filename,
        content_type=content_type,
        file_key=file_key,
        size_bytes=size_bytes,
    )
    logger.info(
        "Created comment attachment '%s' (%d bytes) on comment %s",
        filename, size_bytes, comment_id,
    )
    return suggestion_comment_attachment_to_info(attachment)


def list_attachments(comment_id: UUID) -> list[SuggestionCommentAttachmentInfo]:
    """List all attachments for a single comment."""
    rows = SuggestionCommentAttachment.objects.filter(
        comment_id=comment_id,
    ).order_by("created_at")
    return [suggestion_comment_attachment_to_info(a) for a in rows]


def list_attachments_for_comments(
    comment_ids: list[UUID],
) -> dict[UUID, list[SuggestionCommentAttachmentInfo]]:
    """Batch-fetch attachments for multiple comments to avoid N+1 in templates."""
    if not comment_ids:
        return {}
    rows = SuggestionCommentAttachment.objects.filter(
        comment_id__in=comment_ids,
    ).order_by("comment_id", "created_at")
    result: dict[UUID, list[SuggestionCommentAttachmentInfo]] = {}
    for row in rows:
        result.setdefault(row.comment_id, []).append(
            suggestion_comment_attachment_to_info(row),
        )
    return result


def get_attachment(
    comment_id: UUID,
    attachment_id: UUID,
) -> SuggestionCommentAttachmentInfo:
    """Fetch a single attachment scoped to the given comment.

    Raises NotFoundError if the attachment doesn't exist OR doesn't belong
    to the given comment (defensive against URL-tampering).
    """
    try:
        attachment = SuggestionCommentAttachment.objects.get(
            pk=attachment_id, comment_id=comment_id,
        )
    except SuggestionCommentAttachment.DoesNotExist as exc:
        raise NotFoundError("SuggestionCommentAttachment", str(attachment_id)) from exc
    return suggestion_comment_attachment_to_info(attachment)
