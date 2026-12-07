"""
Read-side Pydantic DTOs returned by repositories.

These are the ONLY types that cross the repo boundary.
Nothing outside tickets/repos/ ever sees a Django ORM model.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


# ─────────────────────────────────────────────────────────────────────
# Organization
# ─────────────────────────────────────────────────────────────────────


class OrganizationSummary(BaseModel):
    """Read-side DTO for Organization."""

    model_config = {"frozen": True}

    id: UUID
    name: str
    slug: str
    tier: str
    client_profile: str
    allowed_email_domains: list[str]
    product_instance_url: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


# ─────────────────────────────────────────────────────────────────────
# Assignee (placed before TicketDetail because
# TicketDetail.assignees references AssigneeInfo)
# ─────────────────────────────────────────────────────────────────────


class AssigneeInfo(BaseModel):
    """Read-side DTO for a TicketAssignee row."""

    model_config = {"frozen": True}

    id: UUID
    ticket_id: UUID
    user_id: UUID
    user_full_name: str = ""
    user_email: str = ""
    user_role: str = ""
    assigned_by_id: UUID | None = None
    assigned_at: datetime


# ─────────────────────────────────────────────────────────────────────
# Ticket
# ─────────────────────────────────────────────────────────────────────


class TicketDetail(BaseModel):
    """Read-side DTO for Ticket."""

    model_config = {"frozen": True}

    id: UUID
    reference_number: int
    title: str
    description: str
    pathway: str
    category: str
    subcategory: str
    subcategory_detail: str = ""
    status: str
    urgency: str
    requester_id: UUID
    organization_id: UUID | None
    assignee_id: UUID | None
    opened_on_behalf: bool
    service_line: str = ""
    resolution_type: str = ""
    # Intake v2 — reporter's structured context
    affected_person: str = ""
    desired_outcome: str = ""
    already_tried: str = ""
    impact_scope: str = ""
    impact_scope_display: str = ""
    source_url: str = ""
    ai_triage: dict | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None

    # Lifecycle timestamps
    triaged_at: datetime | None = None
    started_at: datetime | None = None
    due_date: datetime | None = None

    # Denormalized display names (populated by mapper via select_related)
    requester_name: str = ""
    requester_email: str = ""
    organization_name: str = ""
    organization_slug: str = ""
    organization_tier: str = ""
    assignee_name: str = ""
    assignee_email: str = ""
    assignees: list[AssigneeInfo] = []


# ─────────────────────────────────────────────────────────────────────
# Participant
# ─────────────────────────────────────────────────────────────────────


class ParticipantInfo(BaseModel):
    """Read-side DTO for TicketParticipant."""

    model_config = {"frozen": True}

    id: UUID
    ticket_id: UUID
    user_id: UUID | None
    email: str
    role: str
    added_by_id: UUID | None
    is_active: bool
    notification_token: UUID
    user_role: str = ""
    is_bcc: bool = False
    last_viewed_at: datetime | None = None
    added_at: datetime


# ─────────────────────────────────────────────────────────────────────
# Attachment
# ─────────────────────────────────────────────────────────────────────


class AttachmentInfo(BaseModel):
    """Read-side DTO for Attachment."""

    model_config = {"frozen": True}

    id: UUID
    ticket_id: UUID
    uploaded_by_id: UUID | None
    filename: str
    content_type: str
    supabase_key: str
    size_bytes: int
    created_at: datetime


# ─────────────────────────────────────────────────────────────────────
# EventLog
# ─────────────────────────────────────────────────────────────────────


class EventLogDetail(BaseModel):
    """Read-side DTO for EventLog."""

    model_config = {"frozen": True}

    id: UUID
    ticket_id: UUID
    actor_id: UUID | None
    action: str
    old_value: str
    new_value: str
    metadata: dict | None
    created_at: datetime


# ─────────────────────────────────────────────────────────────────────
# Staff User
# ─────────────────────────────────────────────────────────────────────


class StaffUserSummary(BaseModel):
    """Minimal user info for staff dropdowns."""

    model_config = {"frozen": True}

    id: UUID
    full_name: str
    email: str


# ─────────────────────────────────────────────────────────────────────
# User Detail (Admin Portal)
# ─────────────────────────────────────────────────────────────────────


class UserDetail(BaseModel):
    """Read-side DTO for User management views."""

    model_config = {"frozen": True}

    id: UUID
    email: str
    first_name: str
    last_name: str
    full_name: str
    role: str
    is_org_admin: bool
    is_active: bool
    is_superuser: bool = False
    organization_id: UUID | None = None
    organization_name: str = ""
    created_at: datetime


# ─────────────────────────────────────────────────────────────────────
# Comment
# ─────────────────────────────────────────────────────────────────────


class CommentDetail(BaseModel):
    """Read-side DTO for Comment — full detail for timeline rendering."""

    model_config = {"frozen": True}

    id: UUID
    ticket_id: UUID
    author_id: UUID | None
    author_name: str
    author_email: str
    author_role: str
    author_org_id: UUID | None = None
    comment_type: str
    body: str
    body_rendered: str
    parent_id: UUID | None
    sequence_number: int
    internal_sequence_number: int | None
    timeline_side: str | None
    is_deleted: bool
    deleted_by_id: UUID | None
    deleted_by_role: str = ""
    deleted_at: datetime | None
    is_edited: bool
    created_at: datetime
    updated_at: datetime

    # Parent preview fields (populated when comment is a reply)
    parent_body_preview: str = ""
    parent_author_name: str = ""
    parent_sequence_number: int | None = None

    # Thread root for grouping (computed by walking parent chain)
    thread_root_id: UUID | None = None


class CommentSummary(BaseModel):
    """Read-side DTO for Comment — lightweight for list views."""

    model_config = {"frozen": True}

    id: UUID
    ticket_id: UUID
    author_name: str
    comment_type: str
    sequence_number: int
    body_preview: str
    is_deleted: bool
    created_at: datetime


# ─────────────────────────────────────────────────────────────────────
# Comment Version
# ─────────────────────────────────────────────────────────────────────


class CommentVersionDetail(BaseModel):
    """Read-side DTO for CommentVersion — version history browser."""

    model_config = {"frozen": True}

    id: UUID
    comment_id: UUID
    version_number: int
    body: str
    edited_by_id: UUID | None
    edited_by_name: str
    edited_at: datetime


# ─────────────────────────────────────────────────────────────────────
# Description Version
# ─────────────────────────────────────────────────────────────────────


class DescriptionVersionDetail(BaseModel):
    """Read-side DTO for DescriptionVersion — description history browser."""

    model_config = {"frozen": True}

    id: UUID
    ticket_id: UUID
    version_number: int
    body: str
    edited_by_id: UUID | None
    edited_by_name: str
    edited_at: datetime


# ─────────────────────────────────────────────────────────────────────
# Comment Attachment
# ─────────────────────────────────────────────────────────────────────


class CommentAttachmentInfo(BaseModel):
    """Read-side DTO for CommentAttachment."""

    model_config = {"frozen": True}

    id: UUID
    comment_id: UUID
    file_key: str
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime
    comment_type: str = ""
    comment_author_name: str = ""


# ─────────────────────────────────────────────────────────────────────
# Label
# ─────────────────────────────────────────────────────────────────────


class LabelDetail(BaseModel):
    """Read-side DTO for TicketLabel."""

    model_config = {"frozen": True}

    id: UUID
    name: str
    colour: str
    description: str
    organization_id: UUID | None
    created_by_id: UUID | None
    created_at: datetime


class LabelAssignmentInfo(BaseModel):
    """Read-side DTO for TicketLabelAssignment."""

    model_config = {"frozen": True}

    id: UUID
    ticket_id: UUID
    label_id: UUID
    label_name: str
    label_colour: str
    assigned_by_id: UUID | None
    assigned_at: datetime


# ─────────────────────────────────────────────────────────────────────
# Checklist
# ─────────────────────────────────────────────────────────────────────


class ChecklistItemDetail(BaseModel):
    """Read-side DTO for ChecklistItem."""

    model_config = {"frozen": True}

    id: UUID
    checklist_id: UUID
    text: str
    is_completed: bool
    completed_by_id: UUID | None
    completed_at: datetime | None
    position: int
    created_at: datetime


class ChecklistDetail(BaseModel):
    """Read-side DTO for TicketChecklist with items."""

    model_config = {"frozen": True}

    id: UUID
    ticket_id: UUID
    title: str
    position: int
    created_by_id: UUID | None
    created_at: datetime
    items: list[ChecklistItemDetail] = []


# ─────────────────────────────────────────────────────────────────────
# Custom Field
# ─────────────────────────────────────────────────────────────────────


class CustomFieldDetail(BaseModel):
    """Read-side DTO for TicketCustomField definition."""

    model_config = {"frozen": True}

    id: UUID
    name: str
    field_type: str
    description: str
    options: list[str] | None = None
    is_required: bool
    show_on_card: bool
    is_filterable: bool
    organization_id: UUID | None
    position: int
    created_at: datetime


class CustomFieldValueDetail(BaseModel):
    """Read-side DTO for TicketCustomFieldValue."""

    model_config = {"frozen": True}

    id: UUID
    ticket_id: UUID
    field_id: UUID
    field_name: str
    field_type: str
    value_text: str = ""
    value_number: float | None = None
    value_date: datetime | None = None
    value_boolean: bool | None = None
    display_value: str = ""


# ─────────────────────────────────────────────────────────────────────
# Suggestion Board
# ─────────────────────────────────────────────────────────────────────


class SuggestionDetail(BaseModel):
    """Full detail DTO for suggestion detail page and CRUD."""

    model_config = {"frozen": True}

    id: UUID
    reference_number: int
    title: str
    body: str
    body_rendered: str
    status: str

    author_id: UUID | None
    author_name: str = ""
    author_email: str = ""
    author_role: str = ""
    author_organization_id: UUID | None
    author_organization_name: str = ""
    author_organization_slug: str = ""

    is_deleted: bool
    deleted_by_id: UUID | None
    deleted_at: datetime | None

    vote_count: int = 0
    comment_count: int = 0
    last_activity_at: datetime | None = None

    viewer_has_voted: bool = False
    can_edit: bool = False
    can_delete: bool = False
    can_transition: bool = False

    created_at: datetime
    updated_at: datetime


class SuggestionSummary(BaseModel):
    """Lightweight DTO for board list view."""

    model_config = {"frozen": True}

    id: UUID
    reference_number: int
    title: str
    status: str
    author_name: str = ""
    author_organization_name: str = ""
    vote_count: int = 0
    comment_count: int = 0
    viewer_has_voted: bool = False
    last_activity_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class SuggestionCommentDetail(BaseModel):
    """DTO for a single suggestion comment with viewer-aware anonymization."""

    model_config = {"frozen": True}

    id: UUID
    suggestion_id: UUID
    author_id: UUID | None
    author_name: str = ""
    author_email: str = ""
    author_role: str = ""
    author_organization_id: UUID | None
    author_organization_name: str = ""

    body: str
    body_rendered: str
    parent_id: UUID | None
    sequence_number: int
    timeline_side: str | None

    is_deleted: bool
    deleted_by_id: UUID | None
    deleted_by_role: str = ""
    deleted_at: datetime | None
    is_edited: bool = False

    created_at: datetime
    updated_at: datetime


class SuggestionVoteInfo(BaseModel):
    """DTO for a single suggestion vote row."""

    model_config = {"frozen": True}

    id: UUID
    suggestion_id: UUID
    user_id: UUID
    created_at: datetime


class SuggestionEventDetail(BaseModel):
    """DTO for an immutable suggestion audit event."""

    model_config = {"frozen": True}

    id: UUID
    suggestion_id: UUID
    actor_id: UUID | None
    actor_name: str = ""
    action: str
    old_value: str = ""
    new_value: str = ""
    metadata: dict | None = None
    created_at: datetime


class SuggestionAttachmentInfo(BaseModel):
    """DTO for an attachment on a suggestion itself."""

    model_config = {"frozen": True}

    id: UUID
    suggestion_id: UUID
    uploaded_by_id: UUID | None
    filename: str
    content_type: str = ""
    supabase_key: str
    size_bytes: int
    created_at: datetime


class SuggestionCommentAttachmentInfo(BaseModel):
    """DTO for an attachment on a suggestion comment."""

    model_config = {"frozen": True}

    id: UUID
    comment_id: UUID
    file_key: str
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime
