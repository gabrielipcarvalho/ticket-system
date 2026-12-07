"""
Custom fields repository — CRUD for TicketCustomField and TicketCustomFieldValue.

Returns Pydantic DTOs only. No domain logic.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from uuid import UUID

from django.db import IntegrityError
from django.db.models import Q as models_Q

from tickets.models import TicketCustomField, TicketCustomFieldValue
from tickets.repos.errors import ConflictError, NotFoundError
from tickets.repos.mappers import custom_field_to_dto, custom_field_value_to_dto
from tickets.types.repo_dto import CustomFieldDetail, CustomFieldValueDetail

logger = logging.getLogger(__name__)


# ── Field Definition CRUD ───────────────────────────────────────────


def create_field(
    *,
    name: str,
    field_type: str,
    description: str = "",
    options: list[str] | None = None,
    is_required: bool = False,
    show_on_card: bool = False,
    is_filterable: bool = False,
    organization_id: UUID | None = None,
    created_by_id: UUID | None = None,
) -> CustomFieldDetail:
    """Create a new custom field definition."""
    max_pos = TicketCustomField.objects.filter(organization_id=organization_id).count()
    try:
        field = TicketCustomField.objects.create(
            name=name.strip(),
            field_type=field_type,
            description=description.strip(),
            options=options,
            is_required=is_required,
            show_on_card=show_on_card,
            is_filterable=is_filterable,
            organization_id=organization_id,
            created_by_id=created_by_id,
            position=max_pos,
        )
    except IntegrityError:
        raise ConflictError("A custom field with this name already exists.")
    return custom_field_to_dto(field)


def update_field(
    field_id: UUID,
    **kwargs,
) -> CustomFieldDetail:
    """Update a custom field definition."""
    try:
        field = TicketCustomField.objects.get(id=field_id)
    except TicketCustomField.DoesNotExist:
        raise NotFoundError("CustomField", str(field_id))
    allowed = {"name", "description", "options", "is_required", "show_on_card", "is_filterable"}
    for k, v in kwargs.items():
        if k in allowed and v is not None:
            setattr(field, k, v.strip() if isinstance(v, str) else v)
    try:
        field.save()
    except IntegrityError:
        raise ConflictError("A custom field with this name already exists.")
    return custom_field_to_dto(field)


def delete_field(field_id: UUID) -> None:
    """Delete a custom field and all its values."""
    deleted, _ = TicketCustomField.objects.filter(id=field_id).delete()
    if not deleted:
        raise NotFoundError("CustomField", str(field_id))


def list_fields(*, organization_id: UUID | None = None) -> list[CustomFieldDetail]:
    """List custom fields. If org given, returns global + org-scoped."""
    if organization_id is not None:
        qs = TicketCustomField.objects.filter(
            models_Q(organization__isnull=True) | models_Q(organization_id=organization_id)
        )
    else:
        qs = TicketCustomField.objects.all()
    return [custom_field_to_dto(f) for f in qs]


def get_field(field_id: UUID) -> CustomFieldDetail:
    """Get a single custom field by ID."""
    try:
        field = TicketCustomField.objects.get(id=field_id)
    except TicketCustomField.DoesNotExist:
        raise NotFoundError("CustomField", str(field_id))
    return custom_field_to_dto(field)


# ── Value CRUD ──────────────────────────────────────────────────────


def set_value(
    *,
    ticket_id: UUID,
    field_id: UUID,
    value_text: str = "",
    value_number: float | None = None,
    value_date=None,
    value_boolean: bool | None = None,
    set_by_id: UUID | None = None,
) -> CustomFieldValueDetail:
    """Set or update a custom field value for a ticket."""
    val, created = TicketCustomFieldValue.objects.update_or_create(
        ticket_id=ticket_id,
        field_id=field_id,
        defaults={
            "value_text": value_text,
            "value_number": value_number,
            "value_date": value_date,
            "value_boolean": value_boolean,
            "set_by_id": set_by_id,
        },
    )
    val = TicketCustomFieldValue.objects.select_related("field").get(id=val.id)
    return custom_field_value_to_dto(val)


def get_ticket_values(ticket_id: UUID) -> list[CustomFieldValueDetail]:
    """Get all custom field values for a ticket."""
    vals = (
        TicketCustomFieldValue.objects
        .filter(ticket_id=ticket_id)
        .select_related("field")
        .order_by("field__position", "field__name")
    )
    return [custom_field_value_to_dto(v) for v in vals]


def get_ticket_values_map(ticket_ids: list[UUID]) -> dict[str, list[CustomFieldValueDetail]]:
    """Batch: for each ticket, return its custom field values. String keys."""
    if not ticket_ids:
        return {}
    vals = (
        TicketCustomFieldValue.objects
        .filter(ticket_id__in=ticket_ids)
        .select_related("field")
        .order_by("field__position", "field__name")
    )
    result: dict[str, list[CustomFieldValueDetail]] = defaultdict(list)
    for v in vals:
        result[str(v.ticket_id)].append(custom_field_value_to_dto(v))
    return dict(result)
