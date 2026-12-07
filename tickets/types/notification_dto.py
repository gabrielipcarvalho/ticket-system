"""
Pydantic DTOs for the notifications adapter.

Pure data types — no Django imports. Framework-agnostic.
These define the contract between the notifications adapter and its callers.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, field_validator, model_validator


_EVENT_TYPE_PATTERN = re.compile(
    r"^(ticket_created|ticket_assigned|status_changed"
    r"|ticket_resolved|on_behalf_created"
    r"|comment_added"
    r"|triage_new_ticket|triage_reopened"
    r"|suggestion_posted|suggestion_status_changed|suggestion_comment_added)$"
)


class NotificationRecipient(BaseModel):
    """A single notification recipient with optional unsubscribe URL."""

    model_config = {"frozen": True}

    email: str
    name: str = ""
    unsubscribe_url: str = ""


class NotificationPayload(BaseModel):
    """Payload for a notification event sent via the notifications adapter."""

    model_config = {"frozen": True}

    event_type: str
    ticket_reference: str
    ticket_title: str
    ticket_url: str
    requester_name: str
    requester_email: str
    organization_name: str = ""
    recipients: list[NotificationRecipient]
    old_status: str = ""
    new_status: str = ""
    assignee_name: str = ""
    assignee_email: str = ""
    comment_author_name: str = ""
    comment_body_preview: str = ""
    comment_type: str = ""

    @field_validator("event_type")
    @classmethod
    def validate_event_type(cls, v: str) -> str:
        if not _EVENT_TYPE_PATTERN.match(v):
            raise ValueError(
                f"Invalid event_type '{v}'. Must be one of: "
                "ticket_created, ticket_assigned, status_changed, "
                "ticket_resolved, on_behalf_created, "
                "comment_added, "
                "triage_new_ticket, triage_reopened, "
                "suggestion_posted, suggestion_status_changed, suggestion_comment_added."
            )
        return v

    @model_validator(mode="after")
    def validate_event_specific_fields(self) -> NotificationPayload:
        if self.event_type == "ticket_assigned" and not self.assignee_name:
            raise ValueError(
                "assignee_name is required for ticket_assigned events."
            )
        if self.event_type == "status_changed":
            if not self.old_status:
                raise ValueError(
                    "old_status is required for status_changed events."
                )
            if not self.new_status:
                raise ValueError(
                    "new_status is required for status_changed events."
                )
        if self.event_type == "on_behalf_created" and not self.organization_name:
            raise ValueError(
                "organization_name is required for on_behalf_created events."
            )
        if self.event_type == "comment_added" and not self.comment_author_name:
            raise ValueError(
                "comment_author_name is required for comment_added events."
            )
        return self
