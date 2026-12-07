"""Integration tests for triage staff alerts — NEW and REOPENED ticket emails.

Covers the send_triage_alert dispatch helper plus the view hooks that fire it
on ticket creation and on reopen.

Pattern mirrors test_notifications.py: force the SendGrid adapter (the factory
keys off EMAIL_HOST_PASSWORD) and the locmem backend so mail.outbox captures.
"""

import pytest
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from tickets.notification_dispatch import send_triage_alert
from tickets.repos import assignees_repo, tickets_repo
from tickets.types.dto import TicketDraft


_TRIAGE_SETTINGS = override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST_PASSWORD="test-sendgrid-key",
    DEFAULT_FROM_EMAIL="Support Portal <noreply@example.com>",
    TRIAGE_NOTIFICATION_EMAILS=["triage@example.com"],
)

_INTAKE_DATA = {
    "title": "Login page is broken",
    "description": "I cannot log in since the last update, getting a 500 error.",
    "affected_person": "Test User",
    "desired_outcome": "Fix the broken login flow",
    "already_tried": "Cleared cache and restarted",
    "impact_scope": "one",
}


def _make_ticket_detail(user):
    """Persist a ticket and return it as a TicketDetail DTO (no email sent)."""
    draft = TicketDraft(
        title="Printer is on fire",
        description="x" * 50,
        pathway="issue",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=user.organization_id,
    )
    created = tickets_repo.create_ticket(draft, actor_id=user.id)
    return tickets_repo.get_ticket(created.id)


@pytest.mark.django_db
class TestSendTriageAlert:

    @_TRIAGE_SETTINGS
    def test_new_ticket_alert_sent_to_triage_staff(self, user):
        ticket = _make_ticket_detail(user)
        mail.outbox.clear()
        send_triage_alert(ticket=ticket, kind="new")
        assert len(mail.outbox) == 1
        msg = mail.outbox[0]
        assert msg.to == ["triage@example.com"]
        assert msg.subject.startswith("NEW TICKET")
        assert ("TK-%08d" % ticket.reference_number) in msg.subject

    @_TRIAGE_SETTINGS
    def test_reopened_ticket_alert_subject(self, user):
        ticket = _make_ticket_detail(user)
        mail.outbox.clear()
        send_triage_alert(ticket=ticket, kind="reopened")
        assert len(mail.outbox) == 1
        assert mail.outbox[0].subject.startswith("REOPENED TICKET")

    @_TRIAGE_SETTINGS
    def test_alert_body_includes_reference_and_requester(self, user):
        ticket = _make_ticket_detail(user)
        mail.outbox.clear()
        send_triage_alert(ticket=ticket, kind="new")
        body = mail.outbox[0].body
        assert ("TK-%08d" % ticket.reference_number) in body
        assert ticket.requester_name in body

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST_PASSWORD="test-sendgrid-key",
        TRIAGE_NOTIFICATION_EMAILS=[],
    )
    def test_empty_triage_list_sends_nothing(self, user):
        ticket = _make_ticket_detail(user)
        mail.outbox.clear()
        send_triage_alert(ticket=ticket, kind="new")
        assert len(mail.outbox) == 0

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST_PASSWORD="test-sendgrid-key",
        TRIAGE_NOTIFICATION_EMAILS=["triage@example.com", "triage2@example.com"],
    )
    def test_multiple_triagers_each_emailed(self, user):
        ticket = _make_ticket_detail(user)
        mail.outbox.clear()
        send_triage_alert(ticket=ticket, kind="new")
        assert len(mail.outbox) == 2
        assert {m.to[0] for m in mail.outbox} == {
            "triage@example.com",
            "triage2@example.com",
        }

    @_TRIAGE_SETTINGS
    def test_unknown_kind_sends_nothing(self, user):
        ticket = _make_ticket_detail(user)
        mail.outbox.clear()
        send_triage_alert(ticket=ticket, kind="bogus")
        assert len(mail.outbox) == 0

    @_TRIAGE_SETTINGS
    def test_not_filtered_by_global_unsubscribe(self, user, org):
        # A triager who has globally unsubscribed STILL receives the duty alert.
        User.objects.create_user(
            email="triage@example.com",
            password="testpass123",
            first_name="Taylor",
            last_name="Triage",
            role="staff",
            organization=org,
            global_unsubscribe=True,
        )
        ticket = _make_ticket_detail(user)
        mail.outbox.clear()
        send_triage_alert(ticket=ticket, kind="new")
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == ["triage@example.com"]


@pytest.mark.django_db
class TestTriageAlertViewHooks:

    @_TRIAGE_SETTINGS
    def test_creating_ticket_emails_triage_staff(self, authenticated_client, user):
        mail.outbox.clear()
        resp = authenticated_client.post(
            reverse("ticket_intake", args=["issue"]), _INTAKE_DATA,
        )
        assert resp.status_code == 302
        new_alerts = [m for m in mail.outbox if m.subject.startswith("NEW TICKET")]
        assert len(new_alerts) == 1
        assert new_alerts[0].to == ["triage@example.com"]

    @_TRIAGE_SETTINGS
    def test_reopening_ticket_emails_triage_staff(
        self, staff_authenticated_client, user, staff_user,
    ):
        draft = TicketDraft(
            title="Needs reopening",
            description="x" * 50,
            pathway="issue",
            status="new",
            urgency="medium",
            requester_id=user.id,
            organization_id=user.organization_id,
        )
        created = tickets_repo.create_ticket(draft, actor_id=user.id)
        assignees_repo.add_assignee(ticket_id=created.id, user_id=staff_user.id)
        tickets_repo.update_ticket(
            created.id,
            {
                "status": "resolved",
                "resolved_at": timezone.now(),
                "resolution_type": "completed",
            },
        )
        mail.outbox.clear()
        resp = staff_authenticated_client.post(
            reverse("ticket_transition", args=[created.reference_number]),
            {"action": "reopen"},
        )
        assert resp.status_code in (200, 302)
        reopened_alerts = [
            m for m in mail.outbox if m.subject.startswith("REOPENED TICKET")
        ]
        assert len(reopened_alerts) == 1
        assert reopened_alerts[0].to == ["triage@example.com"]
