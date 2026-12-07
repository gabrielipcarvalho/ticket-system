"""
Notification dispatch — imperative shell helper for sending ticket notifications.

This is NOT a pure service. It has I/O — calls repos and adapters.
It lives in the tickets package as a thin orchestration layer between
views, repos, and the notifications adapter.

Fire-and-forget: send_notification() must NEVER raise exceptions in production.
"""

from __future__ import annotations

import logging
from uuid import UUID

import nh3
from django.conf import settings
from django.core import signing

from tickets.adapters.notifications import get_notifications_adapter
from tickets.repos import assignees_repo, participants_repo, users_repo
from tickets.repos.errors import NotFoundError
from tickets.services.suggestion_permissions import comment_author_display_name
from tickets.types.notification_dto import NotificationPayload, NotificationRecipient
from tickets.types.repo_dto import (
    SuggestionCommentDetail,
    SuggestionDetail,
    TicketDetail,
)

logger = logging.getLogger(__name__)


def send_notification(
    *,
    event_type: str,
    ticket: TicketDetail,
    old_status: str = "",
    new_status: str = "",
    assignee_id: UUID | None = None,
    assignee_name: str = "",
) -> None:
    """
    Top-level entry point for sending ticket notifications.

    Fire-and-forget: never raises in production. In DEBUG mode, re-raises
    so developers see errors immediately.
    """
    try:
        # Collect user IDs that need global unsubscribe checking
        user_ids = _collect_user_ids_for_opt_out_check(
            event_type=event_type,
            ticket=ticket,
            assignee_id=assignee_id,
        )
        global_unsubscribe_ids = users_repo.get_global_unsubscribe_set(user_ids)

        # Resolve recipients based on event type and opt-out status
        recipients = _resolve_recipients(
            event_type=event_type,
            ticket=ticket,
            assignee_id=assignee_id,
            global_unsubscribe_ids=global_unsubscribe_ids,
        )

        if not recipients:
            logger.info(
                "No recipients for %s notification on %s",
                event_type,
                _build_ticket_reference(ticket.reference_number),
            )
            return

        payload = NotificationPayload(
            event_type=event_type,
            ticket_reference=_build_ticket_reference(ticket.reference_number),
            ticket_title=ticket.title,
            ticket_url=_build_ticket_url(ticket.reference_number),
            requester_name=ticket.requester_name,
            requester_email=ticket.requester_email,
            organization_name=ticket.organization_name,
            recipients=recipients,
            old_status=old_status,
            new_status=new_status,
            assignee_name=assignee_name or ticket.assignee_name,
            assignee_email=ticket.assignee_email,
        )

        adapter = get_notifications_adapter()
        adapter.send(payload)

        logger.info(
            "Sent %s notification for %s to %d recipient(s)",
            event_type,
            _build_ticket_reference(ticket.reference_number),
            len(recipients),
        )
    except Exception:
        if settings.DEBUG:
            raise
        logger.exception(
            "Failed to send %s notification for ticket %s",
            event_type,
            ticket.reference_number,
        )


def _collect_user_ids_for_opt_out_check(
    *,
    event_type: str,
    ticket: TicketDetail,
    assignee_id: UUID | None,
) -> list[UUID]:
    """Gather user IDs that need global_unsubscribe batch-checking."""
    user_ids: list[UUID] = []

    # Requester
    if event_type in (
        "ticket_created", "status_changed", "ticket_resolved",
    ):
        user_ids.append(ticket.requester_id)

    # Assignee
    if event_type == "ticket_assigned" and assignee_id is not None:
        user_ids.append(assignee_id)

    # Current ticket assignees (for status/resolved notifications) — fan out to all.
    # Falls back to the cached primary when the junction is empty (legacy tickets pre-Phase-4 backfill,
    # or test fixtures that bypass assignees_repo).
    if event_type in ("status_changed", "ticket_resolved"):
        rows = assignees_repo.list_assignees(ticket.id)
        if rows:
            for a in rows:
                user_ids.append(a.user_id)
        elif ticket.assignee_id is not None:
            user_ids.append(ticket.assignee_id)

    # Participants with user_ids
    if event_type in ("status_changed", "ticket_resolved"):
        participants = participants_repo.list_participants(ticket.id)
        for p in participants:
            if p.user_id is not None:
                user_ids.append(p.user_id)

    # Org admins for on_behalf_created
    if event_type == "on_behalf_created" and ticket.organization_id is not None:
        org_admins = users_repo.list_org_admins(ticket.organization_id)
        for admin in org_admins:
            user_ids.append(admin.id)

    return user_ids


def _resolve_recipients(
    *,
    event_type: str,
    ticket: TicketDetail,
    assignee_id: UUID | None,
    global_unsubscribe_ids: set[UUID],
) -> list[NotificationRecipient]:
    """Build recipient list based on event type and opt-out rules."""
    recipients: list[NotificationRecipient] = []
    seen_emails: set[str] = set()

    def _add(email: str, name: str, unsubscribe_url: str = "") -> None:
        if not email or not email.strip():
            return
        lower = email.lower()
        if lower not in seen_emails:
            seen_emails.add(lower)
            recipients.append(NotificationRecipient(
                email=email,
                name=name,
                unsubscribe_url=unsubscribe_url,
            ))

    if event_type == "on_behalf_created":
        # Org admins ONLY (no staff inbox — ticket_created already covers it)
        if ticket.organization_id is not None:
            org_admins = users_repo.list_org_admins(ticket.organization_id)
            for admin in org_admins:
                if admin.id not in global_unsubscribe_ids:
                    _add(
                        admin.email,
                        admin.full_name,
                        _build_global_unsubscribe_url(admin.id),
                    )
        return recipients

    # Staff inbox is NEVER filtered
    staff_recipient = _make_staff_recipient()
    _add(staff_recipient.email, staff_recipient.name)

    if event_type == "ticket_created":
        # Requester
        if ticket.requester_id not in global_unsubscribe_ids:
            _add(
                ticket.requester_email,
                ticket.requester_name,
                _build_global_unsubscribe_url(ticket.requester_id),
            )

    elif event_type == "ticket_assigned":
        # Newly-added assignee (Phase 6 — look up by user_id since the cache may not match)
        if assignee_id is not None and assignee_id not in global_unsubscribe_ids:
            try:
                added_user = users_repo.get_user(assignee_id)
                _add(
                    added_user.email,
                    added_user.full_name,
                    _build_global_unsubscribe_url(assignee_id),
                )
            except NotFoundError:
                pass

    elif event_type in ("status_changed", "ticket_resolved"):
        # Requester
        if ticket.requester_id not in global_unsubscribe_ids:
            _add(
                ticket.requester_email,
                ticket.requester_name,
                _build_global_unsubscribe_url(ticket.requester_id),
            )

        # Active CC participants
        participants = participants_repo.list_participants(ticket.id)
        for p in participants:
            if not p.is_active:
                continue
            if p.user_id is not None and p.user_id in global_unsubscribe_ids:
                continue
            _add(
                p.email,
                "",
                _build_per_ticket_unsubscribe_url(p.notification_token),
            )

        # All active assignees (Phase 6 — fan out to every assignee, not just the cached primary).
        # Cache fallback for legacy tickets with empty junction.
        rows = assignees_repo.list_assignees(ticket.id)
        if rows:
            for a in rows:
                if a.user_id in global_unsubscribe_ids:
                    continue
                _add(
                    a.user_email,
                    a.user_full_name,
                    _build_global_unsubscribe_url(a.user_id),
                )
        elif ticket.assignee_id is not None and ticket.assignee_id not in global_unsubscribe_ids:
            _add(
                ticket.assignee_email,
                ticket.assignee_name,
                _build_global_unsubscribe_url(ticket.assignee_id),
            )

    return recipients


def _build_ticket_url(reference_number: int) -> str:
    """Build the full ticket URL for email links."""
    site_url = getattr(settings, "SITE_URL", "http://localhost:8000")
    return f"{site_url}/tickets/detail/{reference_number:08d}/"


def _build_ticket_reference(reference_number: int) -> str:
    """Build the formatted ticket reference string."""
    return f"TK-{reference_number:08d}"


def _build_per_ticket_unsubscribe_url(notification_token: UUID) -> str:
    """Build the per-ticket unsubscribe URL using the participant's notification_token."""
    site_url = getattr(settings, "SITE_URL", "http://localhost:8000")
    return f"{site_url}/notifications/unsubscribe/{notification_token}/"


def _build_global_unsubscribe_url(user_id: UUID) -> str:
    """Build the global unsubscribe URL using a signed user ID token."""
    site_url = getattr(settings, "SITE_URL", "http://localhost:8000")
    token = signing.dumps(str(user_id), salt="global-unsubscribe")
    return f"{site_url}/notifications/unsubscribe/global/{token}/"


def _make_staff_recipient() -> NotificationRecipient:
    """Build the staff inbox NotificationRecipient (never filtered)."""
    email = settings.STAFF_NOTIFICATION_EMAIL
    return NotificationRecipient(
        email=email,
        name=settings.BRAND_SITE_NAME,
    )


_TRIAGE_EVENT_BY_KIND = {
    "new": "triage_new_ticket",
    "reopened": "triage_reopened",
}


def send_triage_alert(*, ticket: TicketDetail, kind: str) -> None:
    """Heads-up email to triage staff (TRIAGE_NOTIFICATION_EMAILS) on new/reopened tickets.

    kind: "new" | "reopened". This is an operational duty alert to a fixed staff
    allowlist — like the staff inbox, it is intentionally NOT filtered by
    global_unsubscribe. Fire-and-forget: never raises in production.
    """
    try:
        event_type = _TRIAGE_EVENT_BY_KIND.get(kind)
        if event_type is None:
            logger.error(
                "Unknown triage alert kind %r for ticket %s",
                kind, ticket.reference_number,
            )
            return

        emails = getattr(settings, "TRIAGE_NOTIFICATION_EMAILS", [])
        recipients = [
            NotificationRecipient(email=e, name="")
            for e in emails
            if e and e.strip()
        ]
        if not recipients:
            return

        payload = NotificationPayload(
            event_type=event_type,
            ticket_reference=_build_ticket_reference(ticket.reference_number),
            ticket_title=ticket.title,
            ticket_url=_build_ticket_url(ticket.reference_number),
            requester_name=ticket.requester_name,
            requester_email=ticket.requester_email,
            organization_name=ticket.organization_name,
            recipients=recipients,
        )

        adapter = get_notifications_adapter()
        adapter.send(payload)

        logger.info(
            "Sent %s triage alert for %s to %d recipient(s)",
            event_type,
            payload.ticket_reference,
            len(recipients),
        )
    except Exception:
        if settings.DEBUG:
            raise
        logger.exception(
            "Failed to send triage alert (kind=%s) for ticket %s",
            kind,
            ticket.reference_number,
        )


def send_comment_notification(
    *,
    ticket: TicketDetail,
    comment_type: str,
    author_id: UUID,
    author_name: str,
    body_preview: str,
    mention_ids: list[UUID] | None = None,
) -> None:
    """
    Send notification for a new comment.

    Routing rules:
    - Public/on_behalf: requester + assignee + CC'd participants + @mentioned (minus author)
    - Internal: ONLY staff CC/BCC participants + @mentioned staff (minus author)
    - The staff inbox (STAFF_NOTIFICATION_EMAIL) is NOT included for comments.

    Fire-and-forget: never raises in production.
    """
    try:
        mention_ids = mention_ids or []

        # Collect user IDs for global unsubscribe checking
        all_user_ids: list[UUID] = []

        participants = participants_repo.list_participants(ticket.id)

        is_internal = comment_type == "internal"
        is_stacktrace = comment_type == "stacktrace"

        # Cache the assignees once per call to avoid repeating the query.
        # Fall back to the cached primary when the junction is empty (legacy tickets / test fixtures).
        ticket_assignees = assignees_repo.list_assignees(ticket.id)
        if not ticket_assignees and ticket.assignee_id is not None:
            _fallback = (
                ticket.assignee_id,
                ticket.assignee_name or "",
                ticket.assignee_email or "",
            )
        else:
            _fallback = None

        if not is_stacktrace and not is_internal:
            all_user_ids.append(ticket.requester_id)
            for a in ticket_assignees:
                all_user_ids.append(a.user_id)
            if _fallback is not None:
                all_user_ids.append(_fallback[0])

        for p in participants:
            if p.user_id is not None:
                all_user_ids.append(p.user_id)

        for uid in mention_ids:
            all_user_ids.append(uid)

        global_unsub = users_repo.get_global_unsubscribe_set(all_user_ids)

        # Resolve mentioned users for staff-only filtering on internal notes
        mentioned_user_details = {}
        if mention_ids:
            for uid in mention_ids:
                try:
                    u = users_repo.get_user(uid)
                    mentioned_user_details[uid] = u
                except NotFoundError:
                    pass

        recipients: list[NotificationRecipient] = []
        seen_emails: set[str] = set()

        def _add(email: str, name: str, unsub_url: str = "") -> None:
            if not email or not email.strip():
                return
            lower = email.lower()
            if lower not in seen_emails:
                seen_emails.add(lower)
                recipients.append(NotificationRecipient(
                    email=email,
                    name=name,
                    unsubscribe_url=unsub_url,
                ))

        if is_stacktrace:
            # Stacktrace: skip all requester/assignee/participant routing
            pass
        elif not is_internal:
            # Public/on_behalf: requester (if not author)
            if (
                ticket.requester_id != author_id
                and ticket.requester_id not in global_unsub
            ):
                _add(
                    ticket.requester_email,
                    ticket.requester_name,
                    _build_global_unsubscribe_url(ticket.requester_id),
                )

            # All assignees (skip author, skip globally-unsubscribed) — Phase 6 fan-out.
            # Cache fallback for legacy tickets with empty junction.
            if ticket_assignees:
                for a in ticket_assignees:
                    if a.user_id == author_id or a.user_id in global_unsub:
                        continue
                    _add(
                        a.user_email,
                        a.user_full_name,
                        _build_global_unsubscribe_url(a.user_id),
                    )
            elif _fallback is not None:
                fb_id, fb_name, fb_email = _fallback
                if fb_id != author_id and fb_id not in global_unsub:
                    _add(fb_email, fb_name, _build_global_unsubscribe_url(fb_id))

            # CC'd participants (non-BCC for public, skip author)
            for p in participants:
                if not p.is_active:
                    continue
                if p.user_id == author_id:
                    continue
                if p.user_id is not None and p.user_id in global_unsub:
                    continue
                _add(
                    p.email,
                    "",
                    _build_per_ticket_unsubscribe_url(p.notification_token),
                )
        else:
            # Internal: only staff CC/BCC participants (skip author)
            for p in participants:
                if not p.is_active:
                    continue
                if p.user_id == author_id:
                    continue
                if p.user_id is not None and p.user_id in global_unsub:
                    continue
                # Only staff participants
                if p.user_role not in ("staff", "admin"):
                    continue
                _add(
                    p.email,
                    "",
                    _build_per_ticket_unsubscribe_url(p.notification_token),
                )

        # @mentioned users (skip author, dedup via seen_emails)
        stacktrace_allowed = (
            set(e.lower() for e in getattr(settings, "STACKTRACE_ALLOWED_EMAILS", []))
            if is_stacktrace else None
        )
        for uid in mention_ids:
            if uid == author_id:
                continue
            if uid in global_unsub:
                continue
            u = mentioned_user_details.get(uid)
            if u is None:
                continue
            # For internal notes, only notify staff mentions
            if is_internal and u.role not in ("staff", "admin"):
                continue
            # For stacktrace, only notify users in the allowlist
            if is_stacktrace and u.email.lower() not in stacktrace_allowed:
                continue
            _add(
                u.email,
                u.full_name,
                _build_global_unsubscribe_url(u.id),
            )

        if not recipients:
            logger.info(
                "No recipients for comment_added notification on %s",
                _build_ticket_reference(ticket.reference_number),
            )
            return

        payload = NotificationPayload(
            event_type="comment_added",
            ticket_reference=_build_ticket_reference(ticket.reference_number),
            ticket_title=ticket.title,
            ticket_url=_build_ticket_url(ticket.reference_number),
            requester_name=ticket.requester_name,
            requester_email=ticket.requester_email,
            organization_name=ticket.organization_name,
            recipients=recipients,
            comment_author_name=author_name,
            comment_body_preview=body_preview[:200],
            comment_type=comment_type,
        )

        adapter = get_notifications_adapter()
        adapter.send(payload)

        logger.info(
            "Sent comment_added notification for %s to %d recipient(s)",
            _build_ticket_reference(ticket.reference_number),
            len(recipients),
        )
    except Exception:
        if settings.DEBUG:
            raise
        logger.exception(
            "Failed to send comment_added notification for ticket %s",
            ticket.reference_number,
        )


def _build_suggestion_url(reference_number: int) -> str:
    """Construct an absolute URL to a suggestion detail page."""
    site_url = getattr(settings, "SITE_URL", "http://localhost:8000")
    return f"{site_url}/tickets/suggestions/{reference_number}/"


def _build_suggestion_reference(reference_number: int) -> str:
    """Build the formatted suggestion reference string (SG-00012345)."""
    return f"SG-{reference_number:08d}"


def _plain_text_preview(rendered_html: str, max_chars: int = 200) -> str:
    """Strip HTML tags from rendered body and return a short preview.

    Uses nh3.clean with tags=set() to strip ALL tags safely. Trims whitespace
    and falls back to word-boundary truncation with a trailing ellipsis.
    """
    plain = nh3.clean(rendered_html, tags=set())
    plain = plain.strip()
    if len(plain) <= max_chars:
        return plain
    return plain[:max_chars].rsplit(" ", 1)[0] + "\u2026"


def send_suggestion_posted_notification(suggestion: SuggestionDetail) -> None:
    """Fire-and-forget email to the staff inbox (STAFF_NOTIFICATION_EMAIL) when a new suggestion is posted."""
    try:
        staff_email = getattr(settings, "STAFF_NOTIFICATION_EMAIL", "")
        if not staff_email:
            return

        ref = _build_suggestion_reference(suggestion.reference_number)
        payload = NotificationPayload(
            event_type="suggestion_posted",
            ticket_reference=ref,
            ticket_title=suggestion.title,
            ticket_url=_build_suggestion_url(suggestion.reference_number),
            requester_name=suggestion.author_name,
            requester_email="",
            organization_name=suggestion.author_organization_name,
            recipients=[NotificationRecipient(email=staff_email, name=settings.BRAND_SITE_NAME)],
            comment_body_preview=_plain_text_preview(suggestion.body_rendered, 200),
        )

        adapter = get_notifications_adapter()
        adapter.send(payload)
        logger.info("Sent suggestion_posted notification for %s", ref)
    except Exception:
        if settings.DEBUG:
            raise
        logger.exception("Failed to send suggestion_posted notification")


def send_suggestion_status_changed_notification(
    suggestion: SuggestionDetail,
    *,
    old_status: str,
    new_status: str,
    voter_user_ids: list[UUID],
    commenter_user_ids: list[UUID],
    actor_id: UUID,
) -> None:
    """Fire-and-forget emails to author + previous voters + previous commenters."""
    try:
        recipient_ids: set[UUID] = set()
        if suggestion.author_id:
            recipient_ids.add(suggestion.author_id)
        recipient_ids.update(voter_user_ids)
        recipient_ids.update(commenter_user_ids)
        recipient_ids.discard(actor_id)

        if not recipient_ids:
            return

        id_list = list(recipient_ids)
        unsubscribed = users_repo.get_global_unsubscribe_set(id_list)
        active_ids = [uid for uid in id_list if uid not in unsubscribed]

        if not active_ids:
            return

        users = users_repo.list_users_by_ids(active_ids)
        recipients = [
            NotificationRecipient(
                email=u.email,
                name=u.full_name,
                unsubscribe_url=_build_global_unsubscribe_url(u.id),
            )
            for u in users if u.email
        ]

        if not recipients:
            return

        ref = _build_suggestion_reference(suggestion.reference_number)
        payload = NotificationPayload(
            event_type="suggestion_status_changed",
            ticket_reference=ref,
            ticket_title=suggestion.title,
            ticket_url=_build_suggestion_url(suggestion.reference_number),
            requester_name="",
            requester_email="",
            recipients=recipients,
            old_status=old_status,
            new_status=new_status,
        )

        adapter = get_notifications_adapter()
        adapter.send(payload)
        logger.info(
            "Sent suggestion_status_changed notification for %s to %d recipient(s)",
            ref, len(recipients),
        )
    except Exception:
        if settings.DEBUG:
            raise
        logger.exception("Failed to send suggestion_status_changed notification")


def send_suggestion_comment_added_notification(
    comment: SuggestionCommentDetail,
    suggestion: SuggestionDetail,
    *,
    previous_commenter_ids: list[UUID],
    actor_id: UUID,
) -> None:
    """Fire-and-forget emails to suggestion author + previous commenters."""
    try:
        recipient_ids: set[UUID] = set()
        if suggestion.author_id:
            recipient_ids.add(suggestion.author_id)
        recipient_ids.update(previous_commenter_ids)
        recipient_ids.discard(actor_id)

        if not recipient_ids:
            return

        id_list = list(recipient_ids)
        unsubscribed = users_repo.get_global_unsubscribe_set(id_list)
        active_ids = [uid for uid in id_list if uid not in unsubscribed]

        if not active_ids:
            return

        users = users_repo.list_users_by_ids(active_ids)
        # Client recipients must not learn another client's identity, so recipients
        # are grouped by the author name they are allowed to see (one email each).
        recipients_by_author_name: dict[str, list[NotificationRecipient]] = {}
        for u in users:
            if not u.email:
                continue
            shown_name = comment_author_display_name(
                author_name=comment.author_name,
                author_role=comment.author_role,
                viewer_role=u.role,
            )
            recipients_by_author_name.setdefault(shown_name, []).append(
                NotificationRecipient(
                    email=u.email,
                    name=u.full_name,
                    unsubscribe_url=_build_global_unsubscribe_url(u.id),
                )
            )

        if not recipients_by_author_name:
            return

        ref = _build_suggestion_reference(suggestion.reference_number)
        adapter = get_notifications_adapter()
        recipients = [r for group in recipients_by_author_name.values() for r in group]
        for shown_name, group in recipients_by_author_name.items():
            adapter.send(NotificationPayload(
                event_type="suggestion_comment_added",
                ticket_reference=ref,
                ticket_title=suggestion.title,
                ticket_url=_build_suggestion_url(suggestion.reference_number),
                requester_name="",
                requester_email="",
                recipients=group,
                comment_author_name=shown_name,
                comment_body_preview=_plain_text_preview(comment.body_rendered, 200),
            ))
        logger.info(
            "Sent suggestion_comment_added notification for %s to %d recipient(s)",
            ref, len(recipients),
        )
    except Exception:
        if settings.DEBUG:
            raise
        logger.exception("Failed to send suggestion_comment_added notification")
