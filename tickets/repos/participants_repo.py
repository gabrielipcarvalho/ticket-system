"""
Participant repository — CRUD for the TicketParticipant model.

All ORM access is encapsulated here. Callers receive only Pydantic DTOs.
"""

from __future__ import annotations

import logging
from uuid import UUID

from django.db import IntegrityError
from django.db.models import Q
from django.utils import timezone

from tickets.models import TicketParticipant
from tickets.repos.errors import ConflictError, NotFoundError
from tickets.repos.mappers import participant_to_dto
from tickets.types.repo_dto import ParticipantInfo

logger = logging.getLogger(__name__)


def add_participant(
    *,
    ticket_id: UUID,
    email: str,
    role: str = "cc",
    user_id: UUID | None = None,
    added_by_id: UUID | None = None,
    is_bcc: bool = False,
) -> ParticipantInfo:
    """
    Add a participant to a ticket.

    Raises ConflictError if the email is already a participant on this ticket.
    """
    email = email.strip().lower()
    try:
        participant = TicketParticipant.objects.create(
            ticket_id=ticket_id,
            email=email,
            role=role,
            user_id=user_id,
            added_by_id=added_by_id,
            is_bcc=is_bcc,
        )
    except IntegrityError as exc:
        raise ConflictError(
            f"Participant '{email}' already exists on ticket {ticket_id}."
        ) from exc

    logger.info("Added participant %s to ticket %s (bcc=%s)", email, ticket_id, is_bcc)
    return participant_to_dto(participant)


def list_participants(ticket_id: UUID) -> list[ParticipantInfo]:
    """List all participants for a ticket."""
    qs = TicketParticipant.objects.filter(ticket_id=ticket_id).select_related("user")
    return [participant_to_dto(p) for p in qs]


def promote_bcc_to_cc(ticket_id: UUID, user_email: str) -> bool:
    """
    Flip is_bcc=False for a participant identified by email on a ticket.

    Returns True if a promotion happened, False if no BCC participant found.
    """
    updated = TicketParticipant.objects.filter(
        ticket_id=ticket_id,
        email__iexact=user_email,
        is_bcc=True,
    ).update(is_bcc=False)
    if updated:
        logger.info("Promoted BCC participant %s to CC on ticket %s", user_email, ticket_id)
    return updated > 0


def is_participant(*, ticket_id: UUID, user_email: str) -> bool:
    """Check if a user (by email) is an active participant on a ticket."""
    return TicketParticipant.objects.filter(
        ticket_id=ticket_id,
        email__iexact=user_email,
        is_active=True,
    ).exists()


def list_ticket_ids_as_participant(*, user_email: str) -> list[UUID]:
    """Return ticket IDs where the user is an active participant."""
    return list(
        TicketParticipant.objects.filter(
            email__iexact=user_email,
            is_active=True,
        ).values_list("ticket_id", flat=True)
    )


def remove_participant(participant_id: UUID, ticket_id: UUID | None = None) -> None:
    """
    Remove a participant by ID. Raises NotFoundError if missing.

    If ticket_id is provided, also verifies the participant belongs to that ticket.
    """
    try:
        filters = {"pk": participant_id}
        if ticket_id is not None:
            filters["ticket_id"] = ticket_id
        participant = TicketParticipant.objects.get(**filters)
    except TicketParticipant.DoesNotExist:
        raise NotFoundError("TicketParticipant", str(participant_id))

    email = participant.email
    p_ticket_id = participant.ticket_id
    participant.delete()
    logger.info("Removed participant %s from ticket %s", email, p_ticket_id)


def deactivate_participant_by_token(token: UUID) -> dict:
    """
    Deactivate a participant's notifications by their notification_token.

    Returns dict with ticket_reference. Idempotent — already-inactive is not an error.
    Raises NotFoundError if token does not exist.
    """
    try:
        participant = TicketParticipant.objects.select_related("ticket").get(
            notification_token=token
        )
    except TicketParticipant.DoesNotExist:
        raise NotFoundError("TicketParticipant", str(token))

    if participant.is_active:
        TicketParticipant.objects.filter(pk=participant.pk).update(is_active=False)
        logger.info(
            "Deactivated participant %s on ticket %s via token",
            participant.email,
            participant.ticket_id,
        )

    return {"ticket_reference": f"TK-{participant.ticket.reference_number:08d}"}


def update_last_viewed(*, ticket_id: UUID, user_id: UUID, user_email: str) -> None:
    """
    Update last_viewed_at for a user on a ticket.

    Updates participant rows matching this user (by user_id or email).
    Does NOT create new participant rows — only updates existing ones.
    """
    now = timezone.now()
    updated = TicketParticipant.objects.filter(
        ticket_id=ticket_id,
        user_id=user_id,
    ).update(last_viewed_at=now)
    if updated == 0:
        # Try matching by email (user may be a participant added by email
        # before their user_id was linked)
        TicketParticipant.objects.filter(
            ticket_id=ticket_id,
            email__iexact=user_email,
        ).update(last_viewed_at=now, user_id=user_id)


def get_last_viewed_at(*, ticket_id: UUID, user_id: UUID, user_email: str = ""):
    """
    Return the last_viewed_at datetime for a user on a ticket, or None.

    Checks participant rows by user_id first, then by email.
    """
    q = Q(ticket_id=ticket_id) & (Q(user_id=user_id) | Q(email__iexact=user_email))
    row = TicketParticipant.objects.filter(q).values_list(
        "last_viewed_at", flat=True,
    ).order_by("-last_viewed_at").first()
    return row
