"""
Pydantic DTOs — pure boundary types for the service layer.

No Django imports. Framework-agnostic. Immutable where possible.
These are the inputs and outputs of the pure service functions.
"""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field, field_validator


# ─────────────────────────────────────────────────────────────────────
# Inputs (what callers pass to services)
# ─────────────────────────────────────────────────────────────────────


class CreateTicketInput(BaseModel):
    """Input for the create_ticket service."""

    title: str = Field(..., min_length=3, max_length=300)
    description: str = Field(..., min_length=10)
    pathway: str
    requester_id: UUID
    organization_id: UUID | None = None
    opened_on_behalf: bool = False
    service_line: str = ""
    affected_person: str = Field(..., min_length=1, max_length=500)
    desired_outcome: str = Field(..., min_length=5)
    already_tried: str = Field(..., min_length=1)
    impact_scope: str = Field(..., pattern="^(one|several|everyone|unknown)$")
    source_url: str = Field(default="", max_length=2048)

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Title cannot be blank.")
        return v.strip()

    @field_validator("description")
    @classmethod
    def description_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Description cannot be blank.")
        return v.strip()

    @field_validator("affected_person", "desired_outcome", "already_tried")
    @classmethod
    def strip_required_text(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("This field cannot be blank or whitespace only.")
        return stripped

    @field_validator("source_url")
    @classmethod
    def strip_source_url(cls, v: str) -> str:
        return v.strip()


class ClassifyInput(BaseModel):
    """Input for the classify service."""

    category: str
    subcategory: str
    impact_scope: str = "single_user"
    risk_flags: dict[str, bool] = Field(default_factory=dict)


class TransitionInput(BaseModel):
    """Input for the transition service."""

    current_status: str
    action: str


# ─────────────────────────────────────────────────────────────────────
# Outputs (what services return)
# ─────────────────────────────────────────────────────────────────────


class TicketDraft(BaseModel):
    """Output of create_ticket — a validated, normalized ticket ready to persist."""

    model_config = {"frozen": True}

    title: str
    description: str
    pathway: str
    status: str
    urgency: str
    requester_id: UUID
    organization_id: UUID | None = None
    opened_on_behalf: bool = False
    service_line: str = ""
    affected_person: str = ""
    desired_outcome: str = ""
    already_tried: str = ""
    impact_scope: str = ""
    source_url: str = ""


class ClassificationResult(BaseModel):
    """Output of classify — the computed classification for a ticket."""

    model_config = {"frozen": True}

    category: str
    subcategory: str
    urgency: str
    impact_scope: str
    risk_flags: dict[str, bool]


class TransitionResult(BaseModel):
    """Output of transition — the new status and an event entry."""

    model_config = {"frozen": True}

    old_status: str
    new_status: str
    action: str


class EventEntry(BaseModel):
    """Pure data describing a ticket event (for the EventLog)."""

    model_config = {"frozen": True}

    action: str
    old_value: str = ""
    new_value: str = ""
    metadata: dict | None = None


# ─────────────────────────────────────────────────────────────────────
# Kanban Board (what build_board returns)
# ─────────────────────────────────────────────────────────────────────


class BoardColumn(BaseModel):
    """A single column in the Kanban board (e.g. one status, one org, one urgency)."""

    model_config = {"frozen": True}

    key: str
    label: str
    accent_class: str
    ticket_ids: list[str] = Field(default_factory=list)
    count: int = 0
    wip_limit: int | None = None
    wip_exceeded: bool = False


class SwimlaneBucket(BaseModel):
    """A row in the board — groups columns under a swimlane heading."""

    model_config = {"frozen": True}

    key: str
    label: str
    columns: list[BoardColumn] = Field(default_factory=list)
    total: int = 0


class BoardData(BaseModel):
    """Complete board state returned by build_board()."""

    model_config = {"frozen": True}

    column_mode: str
    swimlane_mode: str
    swimlanes: list[SwimlaneBucket] = Field(default_factory=list)
    column_headers: list[BoardColumn] = Field(default_factory=list)
    total_tickets: int = 0
    capped: bool = False
