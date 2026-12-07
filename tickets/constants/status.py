"""
Ticket lifecycle status definitions and transition rules.

The state machine enforces valid transitions. Services call
`get_valid_transitions(current_status)` to determine what
actions are available. Invalid transitions raise domain errors.

State diagram:
  NEW ──(classify)──▶ TRIAGED ──(assign)──▶ IN_PROGRESS ──(resolve)──▶ RESOLVED
    │                                             ▲              │
    │                                             └──(reopen)────┘
    │                                             ▲
    │                                  (back_to_triage)
    │                                             │
    │                                       IN_PROGRESS
    │                                             │
    └──────────── (cancel) ──────────────────────►RESOLVED (resolution_type=cancelled)
         from NEW, TRIAGED, or IN_PROGRESS
"""

from django.db import models


class TicketStatus(models.TextChoices):
    NEW = "new", "New"
    TRIAGED = "triaged", "Reviewed"
    IN_PROGRESS = "in_progress", "In Progress"
    RESOLVED = "resolved", "Resolved"


# Maps each status to the set of statuses it can transition TO.
# Actions are the command names used by the transition service.
TRANSITIONS: dict[TicketStatus, dict[str, TicketStatus]] = {
    TicketStatus.NEW: {
        "triage": TicketStatus.TRIAGED,
        "cancel": TicketStatus.RESOLVED,
    },
    TicketStatus.TRIAGED: {
        "start": TicketStatus.IN_PROGRESS,
        "cancel": TicketStatus.RESOLVED,
    },
    TicketStatus.IN_PROGRESS: {
        "resolve": TicketStatus.RESOLVED,
        "back_to_triage": TicketStatus.TRIAGED,
        "cancel": TicketStatus.RESOLVED,
    },
    TicketStatus.RESOLVED: {
        "reopen": TicketStatus.IN_PROGRESS,
    },
}


def get_valid_transitions(status: TicketStatus) -> dict[str, TicketStatus]:
    """Return {action_name: target_status} for a given current status."""
    return TRANSITIONS.get(status, {})
