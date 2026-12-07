"""
Labels repository — CRUD for TicketLabel and TicketLabelAssignment.

Returns Pydantic DTOs only. No domain logic.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from uuid import UUID

from django.db import IntegrityError
from django.db.models import Count, Q as models_Q

from tickets.models import TicketLabel, TicketLabelAssignment
from tickets.repos.errors import ConflictError, NotFoundError, WriteFailedError
from tickets.repos.mappers import label_assignment_to_dto, label_to_dto
from tickets.types.repo_dto import LabelAssignmentInfo, LabelDetail

logger = logging.getLogger(__name__)

_HEX_COLOUR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _validate_colour(colour: str) -> None:
    """Validate hex colour format."""
    if not _HEX_COLOUR_RE.match(colour):
        raise WriteFailedError("Colour must be a valid hex colour (e.g. #ef4444).")


# ── Label CRUD ──────────────────────────────────────────────────────


def create_label(
    *,
    name: str,
    colour: str = "#8b5cf6",
    description: str = "",
    organization_id: UUID | None = None,
    created_by_id: UUID | None = None,
) -> LabelDetail:
    """Create a new label."""
    _validate_colour(colour)
    try:
        label = TicketLabel.objects.create(
            name=name.strip(),
            colour=colour.strip(),
            description=description.strip(),
            organization_id=organization_id,
            created_by_id=created_by_id,
        )
    except IntegrityError:
        raise ConflictError("A label with this name already exists for this scope.")
    return label_to_dto(label)


def update_label(
    label_id: UUID,
    *,
    name: str | None = None,
    colour: str | None = None,
    description: str | None = None,
) -> LabelDetail:
    """Update an existing label."""
    try:
        label = TicketLabel.objects.get(id=label_id)
    except TicketLabel.DoesNotExist:
        raise NotFoundError("Label", str(label_id))
    if name is not None:
        label.name = name.strip()
    if colour is not None:
        _validate_colour(colour)
        label.colour = colour.strip()
    if description is not None:
        label.description = description.strip()
    try:
        label.save()
    except IntegrityError:
        raise ConflictError("A label with this name already exists for this scope.")
    return label_to_dto(label)


def delete_label(label_id: UUID) -> None:
    """Delete a label and all its assignments."""
    deleted, _ = TicketLabel.objects.filter(id=label_id).delete()
    if not deleted:
        raise NotFoundError("Label", str(label_id))


def list_labels(*, organization_id: UUID | None = None) -> list[LabelDetail]:
    """List labels. If organization_id given, returns global + org-scoped labels."""
    if organization_id is not None:
        qs = TicketLabel.objects.filter(
            models_Q(organization__isnull=True) | models_Q(organization_id=organization_id)
        )
    else:
        qs = TicketLabel.objects.all()
    return [label_to_dto(lbl) for lbl in qs]


def get_label(label_id: UUID) -> LabelDetail:
    """Get a single label by ID."""
    try:
        label = TicketLabel.objects.get(id=label_id)
    except TicketLabel.DoesNotExist:
        raise NotFoundError("Label", str(label_id))
    return label_to_dto(label)


# ── Assignment ──────────────────────────────────────────────────────


def assign_label(
    *,
    ticket_id: UUID,
    label_id: UUID,
    assigned_by_id: UUID | None = None,
) -> LabelAssignmentInfo:
    """Assign a label to a ticket."""
    try:
        assignment = TicketLabelAssignment.objects.create(
            ticket_id=ticket_id,
            label_id=label_id,
            assigned_by_id=assigned_by_id,
        )
    except IntegrityError:
        raise ConflictError("This label is already assigned to this ticket.")
    # Reload with label for DTO mapping
    assignment = TicketLabelAssignment.objects.select_related("label").get(id=assignment.id)
    return label_assignment_to_dto(assignment)


def remove_label(*, ticket_id: UUID, label_id: UUID) -> None:
    """Remove a label from a ticket."""
    deleted, _ = TicketLabelAssignment.objects.filter(
        ticket_id=ticket_id, label_id=label_id,
    ).delete()
    if not deleted:
        raise NotFoundError("LabelAssignment", f"{ticket_id}/{label_id}")


def list_ticket_labels(ticket_id: UUID) -> list[LabelDetail]:
    """List all labels assigned to a ticket."""
    assignments = TicketLabelAssignment.objects.filter(
        ticket_id=ticket_id,
    ).select_related("label").order_by("label__name")
    return [label_to_dto(a.label) for a in assignments]


def list_tickets_by_label(label_id: UUID) -> list[UUID]:
    """Return ticket IDs that have a given label assigned."""
    return list(
        TicketLabelAssignment.objects.filter(label_id=label_id)
        .values_list("ticket_id", flat=True)
    )


def list_tickets_by_labels(label_ids: list[UUID]) -> list[UUID]:
    """Return ticket IDs that have ALL given labels (AND logic). Single query."""
    if not label_ids:
        return []
    return list(
        TicketLabelAssignment.objects.filter(label_id__in=label_ids)
        .values("ticket_id")
        .annotate(match_count=Count("label_id"))
        .filter(match_count=len(label_ids))
        .values_list("ticket_id", flat=True)
    )


def get_ticket_labels_map(ticket_ids: list[UUID]) -> dict[str, list[LabelDetail]]:
    """Batch fetch labels for multiple tickets. Returns {str(ticket_id): [LabelDetail]}."""
    if not ticket_ids:
        return {}
    assignments = (
        TicketLabelAssignment.objects
        .filter(ticket_id__in=ticket_ids)
        .select_related("label")
        .order_by("label__name")
    )
    result: dict[str, list[LabelDetail]] = defaultdict(list)
    for a in assignments:
        result[str(a.ticket_id)].append(label_to_dto(a.label))
    return dict(result)


