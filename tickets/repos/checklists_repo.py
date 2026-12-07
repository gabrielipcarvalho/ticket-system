"""
Checklists repository — CRUD for TicketChecklist and ChecklistItem.

Returns Pydantic DTOs only. No domain logic.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from uuid import UUID

from django.db.models import Count, Q
from django.utils import timezone

from tickets.models import ChecklistItem, TicketChecklist
from tickets.repos.errors import NotFoundError
from tickets.repos.mappers import checklist_item_to_dto, checklist_to_dto
from tickets.types.repo_dto import ChecklistDetail, ChecklistItemDetail

logger = logging.getLogger(__name__)


# ── Checklist CRUD ──────────────────────────────────────────────────


def verify_checklist_ownership(checklist_id: UUID, ticket_id: UUID) -> None:
    """Verify a checklist belongs to the given ticket. Raises NotFoundError if not."""
    if not TicketChecklist.objects.filter(id=checklist_id, ticket_id=ticket_id).exists():
        raise NotFoundError("Checklist", str(checklist_id))


def create_checklist(
    *,
    ticket_id: UUID,
    title: str = "Checklist",
    created_by_id: UUID | None = None,
) -> ChecklistDetail:
    """Create a new checklist on a ticket."""
    max_pos = TicketChecklist.objects.filter(ticket_id=ticket_id).count()
    cl = TicketChecklist.objects.create(
        ticket_id=ticket_id,
        title=title.strip(),
        created_by_id=created_by_id,
        position=max_pos,
    )
    return checklist_to_dto(cl, items=[])


def update_checklist(checklist_id: UUID, *, title: str) -> ChecklistDetail:
    """Update a checklist's title."""
    try:
        cl = TicketChecklist.objects.get(id=checklist_id)
    except TicketChecklist.DoesNotExist:
        raise NotFoundError("Checklist", str(checklist_id))
    cl.title = title.strip()
    cl.save()
    return checklist_to_dto(cl, items=[])


def delete_checklist(checklist_id: UUID) -> None:
    """Delete a checklist and all its items."""
    deleted, _ = TicketChecklist.objects.filter(id=checklist_id).delete()
    if not deleted:
        raise NotFoundError("Checklist", str(checklist_id))


def list_checklists(ticket_id: UUID) -> list[ChecklistDetail]:
    """List all checklists for a ticket, including items."""
    checklists = (
        TicketChecklist.objects
        .filter(ticket_id=ticket_id)
        .prefetch_related("items")
        .order_by("position", "created_at")
    )
    result = []
    for cl in checklists:
        items = list(cl.items.all().order_by("position", "created_at"))
        result.append(checklist_to_dto(cl, items=items))
    return result


# ── Item CRUD ───────────────────────────────────────────────────────


def create_item(
    *,
    checklist_id: UUID,
    text: str,
) -> ChecklistItemDetail:
    """Add an item to a checklist."""
    try:
        cl = TicketChecklist.objects.get(id=checklist_id)
    except TicketChecklist.DoesNotExist:
        raise NotFoundError("Checklist", str(checklist_id))
    max_pos = ChecklistItem.objects.filter(checklist_id=checklist_id).count()
    item = ChecklistItem.objects.create(
        checklist=cl,
        text=text.strip(),
        position=max_pos,
    )
    return checklist_item_to_dto(item)


def update_item(
    item_id: UUID,
    *,
    text: str,
) -> ChecklistItemDetail:
    """Update a checklist item's text."""
    try:
        item = ChecklistItem.objects.get(id=item_id)
    except ChecklistItem.DoesNotExist:
        raise NotFoundError("ChecklistItem", str(item_id))
    item.text = text.strip()
    item.save()
    return checklist_item_to_dto(item)


def toggle_item(
    item_id: UUID,
    *,
    completed_by_id: UUID | None = None,
) -> ChecklistItemDetail:
    """Toggle an item's completion status."""
    try:
        item = ChecklistItem.objects.get(id=item_id)
    except ChecklistItem.DoesNotExist:
        raise NotFoundError("ChecklistItem", str(item_id))
    item.is_completed = not item.is_completed
    if item.is_completed:
        item.completed_by_id = completed_by_id
        item.completed_at = timezone.now()
    else:
        item.completed_by_id = None
        item.completed_at = None
    item.save()
    return checklist_item_to_dto(item)


def delete_item(item_id: UUID) -> None:
    """Delete a checklist item."""
    deleted, _ = ChecklistItem.objects.filter(id=item_id).delete()
    if not deleted:
        raise NotFoundError("ChecklistItem", str(item_id))


# ── Progress ────────────────────────────────────────────────────────


def get_checklist_progress(ticket_ids: list[UUID]) -> dict[str, tuple[int, int]]:
    """Batch: for each ticket, return (completed_count, total_count). String keys."""
    if not ticket_ids:
        return {}
    rows = (
        ChecklistItem.objects
        .filter(checklist__ticket_id__in=ticket_ids)
        .values("checklist__ticket_id")
        .annotate(
            total=Count("id"),
            done=Count("id", filter=Q(is_completed=True)),
        )
    )
    result: dict[str, tuple[int, int]] = {}
    for row in rows:
        tid = str(row["checklist__ticket_id"])
        result[tid] = (row["done"], row["total"])
    return result
