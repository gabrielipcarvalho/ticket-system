"""
Notifications adapter — email sending interface + implementations.

Protocol + ConsoleNotificationsAdapter (logs to Python logger)
         + SendGridNotificationsAdapter (sends via Django EmailMultiAlternatives).

Selected via factory: get_notifications_adapter() checks EMAIL_HOST_PASSWORD.
"""

from __future__ import annotations

import logging
from typing import Protocol, runtime_checkable

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from config.branding import get_brand_context
from tickets.types.notification_dto import NotificationPayload

logger = logging.getLogger(__name__)


# Event type → email subject template
_SUBJECT_MAP = {
    "ticket_created": "[{ref}] Ticket created: {title}",
    "ticket_assigned": "[{ref}] Assigned to {assignee_name}",
    "status_changed": "[{ref}] Status updated: {new_status}",
    "ticket_resolved": "[{ref}] Ticket resolved",
    "on_behalf_created": "[{ref}] Ticket created on behalf of {org_name}",
    "comment_added": "[{ref}] New comment from {comment_author_name}",
    "triage_new_ticket": "NEW TICKET [{ref}]: {title}",
    "triage_reopened": "REOPENED TICKET [{ref}]: {title}",
    "suggestion_posted": "[{ref}] New suggestion: {title}",
    "suggestion_status_changed": "[{ref}] Suggestion status: {new_status}",
    "suggestion_comment_added": "[{ref}] New comment on suggestion from {comment_author_name}",
}


# ─────────────────────────────────────────────────────────────────────
# Protocol
# ─────────────────────────────────────────────────────────────────────


@runtime_checkable
class NotificationsAdapter(Protocol):
    """Interface for sending ticket-related notifications."""

    def send(self, payload: NotificationPayload) -> None:
        """Send a notification to all recipients in the payload."""
        ...


# ─────────────────────────────────────────────────────────────────────
# Console implementation (dev — logs messages instead of sending)
# ─────────────────────────────────────────────────────────────────────


class ConsoleNotificationsAdapter:
    """Logs notification payloads to the Python logger at INFO level."""

    def send(self, payload: NotificationPayload) -> None:
        recipient_emails = [r.email for r in payload.recipients]
        logger.info(
            "[NOTIFICATION] %s %s → %s",
            payload.event_type,
            payload.ticket_reference,
            ", ".join(recipient_emails),
        )


# ─────────────────────────────────────────────────────────────────────
# SendGrid implementation (production — sends via SMTP)
# ─────────────────────────────────────────────────────────────────────


class SendGridNotificationsAdapter:
    """Sends emails via Django's EmailMultiAlternatives (SMTP/SendGrid)."""

    def send(self, payload: NotificationPayload) -> None:
        if not payload.recipients:
            return

        subject = self._build_subject(payload)
        from_email = settings.DEFAULT_FROM_EMAIL

        for recipient in payload.recipients:
            try:
                context = {
                    "payload": payload,
                    "recipient": recipient,
                    "brand": get_brand_context(),
                }

                html_template = f"emails/{payload.event_type}.html"
                text_template = f"emails/{payload.event_type}.txt"

                text_body = render_to_string(text_template, context)
                html_body = render_to_string(html_template, context)

                msg = EmailMultiAlternatives(
                    subject=subject,
                    body=text_body,
                    from_email=from_email,
                    to=[recipient.email],
                )
                msg.attach_alternative(html_body, "text/html")
                if recipient.unsubscribe_url:
                    msg.extra_headers["List-Unsubscribe"] = f"<{recipient.unsubscribe_url}>"
                msg.send(fail_silently=False)
            except Exception:
                if settings.DEBUG:
                    raise
                logger.exception(
                    "Failed to send %s notification to %s for %s",
                    payload.event_type,
                    recipient.email,
                    payload.ticket_reference,
                )

    @staticmethod
    def _build_subject(payload: NotificationPayload) -> str:
        template = _SUBJECT_MAP.get(payload.event_type, "[{ref}] Notification")
        title_truncated = payload.ticket_title[:50]
        return template.format(
            ref=payload.ticket_reference,
            title=title_truncated,
            assignee_name=payload.assignee_name,
            new_status=payload.new_status,
            org_name=payload.organization_name,
            comment_author_name=payload.comment_author_name,
        )


# ─────────────────────────────────────────────────────────────────────
# Factory
# ─────────────────────────────────────────────────────────────────────


def get_notifications_adapter() -> NotificationsAdapter:
    """Return the notifications adapter based on EMAIL_HOST_PASSWORD."""
    email_password = getattr(settings, "EMAIL_HOST_PASSWORD", "")
    if email_password:
        return SendGridNotificationsAdapter()
    return ConsoleNotificationsAdapter()
