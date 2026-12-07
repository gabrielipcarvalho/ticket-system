"""
Attachment repository — CRUD for Attachment metadata records.

File I/O (upload/download) is handled by the storage adapter.
This repo only manages the database rows that track attachment metadata.
"""

from __future__ import annotations

import logging
from uuid import UUID

from tickets.models import Attachment
from tickets.repos.errors import NotFoundError
from tickets.repos.mappers import attachment_to_dto
from tickets.types.repo_dto import AttachmentInfo

logger = logging.getLogger(__name__)


def create_attachment(
    *,
    ticket_id: UUID,
    uploaded_by_id: UUID | None,
    filename: str,
    content_type: str,
    supabase_key: str,
    size_bytes: int,
) -> AttachmentInfo:
    """Create an attachment metadata record. Returns an AttachmentInfo DTO."""
    attachment = Attachment.objects.create(
        ticket_id=ticket_id,
        uploaded_by_id=uploaded_by_id,
        filename=filename,
        content_type=content_type,
        supabase_key=supabase_key,
        size_bytes=size_bytes,
    )
    logger.info(
        "Created attachment '%s' (%d bytes) on ticket %s",
        filename,
        size_bytes,
        ticket_id,
    )
    return attachment_to_dto(attachment)


def list_attachments(ticket_id: UUID) -> list[AttachmentInfo]:
    """List all attachments for a ticket."""
    qs = Attachment.objects.filter(ticket_id=ticket_id)
    return [attachment_to_dto(a) for a in qs]


def delete_attachment(attachment_id: UUID) -> str:
    """
    Delete an attachment record by ID.

    Returns the supabase_key so the caller can also delete from storage.
    Raises NotFoundError if the attachment does not exist.
    """
    try:
        attachment = Attachment.objects.get(pk=attachment_id)
    except Attachment.DoesNotExist:
        raise NotFoundError("Attachment", str(attachment_id))

    key = attachment.supabase_key
    filename = attachment.filename
    ticket_id = attachment.ticket_id
    attachment.delete()
    logger.info("Deleted attachment '%s' from ticket %s", filename, ticket_id)
    return key
