"""
SuggestionAttachment repository — CRUD for suggestion attachment metadata.

File I/O (upload/download) is handled by the storage adapter.
This repo only manages the database rows that track attachment metadata.
"""

from __future__ import annotations

import logging
from uuid import UUID

from tickets.models import SuggestionAttachment
from tickets.repos.errors import NotFoundError
from tickets.repos.mappers import suggestion_attachment_to_info
from tickets.types.repo_dto import SuggestionAttachmentInfo

logger = logging.getLogger(__name__)


def create_attachment(
    *,
    suggestion_id: UUID,
    uploaded_by_id: UUID | None,
    filename: str,
    content_type: str,
    supabase_key: str,
    size_bytes: int,
) -> SuggestionAttachmentInfo:
    """Create a SuggestionAttachment metadata row. Returns DTO."""
    attachment = SuggestionAttachment.objects.create(
        suggestion_id=suggestion_id,
        uploaded_by_id=uploaded_by_id,
        filename=filename,
        content_type=content_type,
        supabase_key=supabase_key,
        size_bytes=size_bytes,
    )
    logger.info(
        "Created suggestion attachment '%s' (%d bytes) on suggestion %s",
        filename, size_bytes, suggestion_id,
    )
    return suggestion_attachment_to_info(attachment)


def list_attachments(suggestion_id: UUID) -> list[SuggestionAttachmentInfo]:
    """List all attachments for a suggestion, ordered by created_at."""
    rows = SuggestionAttachment.objects.filter(
        suggestion_id=suggestion_id,
    ).order_by("created_at")
    return [suggestion_attachment_to_info(a) for a in rows]


def get_attachment(
    suggestion_id: UUID,
    attachment_id: UUID,
) -> SuggestionAttachmentInfo:
    """Fetch a single attachment scoped to the given suggestion.

    Raises NotFoundError if the attachment doesn't exist OR doesn't belong
    to the given suggestion (defensive against URL-tampering with arbitrary
    attachment ids paired with a different suggestion).
    """
    try:
        attachment = SuggestionAttachment.objects.get(
            pk=attachment_id, suggestion_id=suggestion_id,
        )
    except SuggestionAttachment.DoesNotExist as exc:
        raise NotFoundError("SuggestionAttachment", str(attachment_id)) from exc
    return suggestion_attachment_to_info(attachment)
