"""
Integration tests for M7 Round 2: notification triggers and dispatch.

Covers: send_notification dispatch, recipient resolution, opt-out filtering,
fire-and-forget error handling, and new repo functions.
"""

import logging
import secrets
from unittest.mock import patch

import pytest
from django.core import mail
from django.test import override_settings

from accounts.models import User
from tickets.models import Ticket, TicketParticipant
from tickets.notification_dispatch import send_notification
from tickets.repos import tickets_repo, users_repo
from tickets.repos.mappers import ticket_to_dto


# ─────────────────────────────────────────────────────────────────────
# Shared settings decorator for email capture
# ─────────────────────────────────────────────────────────────────────

_EMAIL_SETTINGS = override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST_PASSWORD="test-key",
    SITE_URL="https://support.example.com",
    STAFF_NOTIFICATION_EMAIL="tickets@example.com",
)


# ─────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────


def _next_ref():
    """Generate a random 8-digit reference number for tests."""
    return secrets.randbelow(90000000) + 10000000


def _make_ticket(user, org, **overrides):
    """Create a Ticket ORM instance and return a TicketDetail DTO."""
    defaults = {
        "title": "Test notification ticket",
        "description": "Testing notification dispatch",
        "pathway": "issue",
        "requester": user,
        "organization": org,
        "reference_number": _next_ref(),
    }
    defaults.update(overrides)
    ticket = Ticket.objects.create(**defaults)
    # Re-fetch with select_related for proper mapper conversion
    ticket = Ticket.objects.select_related(
        "requester", "organization", "assignee"
    ).get(pk=ticket.pk)
    return ticket_to_dto(ticket)


# ─────────────────────────────────────────────────────────────────────
# ticket_created
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestTicketCreatedNotification:

    @_EMAIL_SETTINGS
    def test_sends_to_requester_and_staff(self, user, org):
        ticket = _make_ticket(user, org)
        send_notification(event_type="ticket_created", ticket=ticket)
        assert len(mail.outbox) == 2
        to_addrs = {msg.to[0] for msg in mail.outbox}
        assert "tickets@example.com" in to_addrs
        assert user.email in to_addrs

    @_EMAIL_SETTINGS
    def test_requester_globally_unsubscribed(self, user, org):
        user.global_unsubscribe = True
        user.save(update_fields=["global_unsubscribe"])
        ticket = _make_ticket(user, org)
        send_notification(event_type="ticket_created", ticket=ticket)
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == ["tickets@example.com"]


# ─────────────────────────────────────────────────────────────────────
# on_behalf_created
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestOnBehalfCreatedNotification:

    @_EMAIL_SETTINGS
    def test_sends_to_org_admins_only(self, user, org, staff_user):
        org_admin = User.objects.create_user(
            email="orgadmin_notif@testcorp.example.com",
            password="testpass123",
            first_name="OrgAdmin",
            last_name="Notif",
            organization=org,
            is_org_admin=True,
        )
        ticket = _make_ticket(staff_user, org, opened_on_behalf=True)
        send_notification(event_type="on_behalf_created", ticket=ticket)
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [org_admin.email]

    @_EMAIL_SETTINGS
    def test_no_org_admins_sends_nothing(self, user, org, staff_user):
        ticket = _make_ticket(staff_user, org, opened_on_behalf=True)
        send_notification(event_type="on_behalf_created", ticket=ticket)
        assert len(mail.outbox) == 0


# ─────────────────────────────────────────────────────────────────────
# ticket_assigned
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestTicketAssignedNotification:

    @_EMAIL_SETTINGS
    def test_sends_to_assignee_and_staff(self, user, org, staff_user):
        """Mirror the real view flow: create without assignee, then update_ticket to assign."""
        from tickets.repos import tickets_repo

        ticket_orm = Ticket.objects.create(
            title="Assign test",
            description="Testing assign",
            pathway="issue",
            requester=user,
            organization=org,
            reference_number=_next_ref(),
        )
        # This mirrors ticket_assign_view: update_ticket sets assignee_id
        updated_ticket = tickets_repo.update_ticket(
            ticket_orm.pk, {"assignee_id": staff_user.id}
        )
        send_notification(
            event_type="ticket_assigned",
            ticket=updated_ticket,
            assignee_id=staff_user.id,
            assignee_name=staff_user.get_full_name(),
        )
        assert len(mail.outbox) == 2
        to_addrs = {msg.to[0] for msg in mail.outbox}
        assert "tickets@example.com" in to_addrs
        assert staff_user.email in to_addrs

    @_EMAIL_SETTINGS
    def test_assignee_globally_unsubscribed(self, user, org, staff_user):
        """Mirror real flow with global unsubscribe."""
        from tickets.repos import tickets_repo

        staff_user.global_unsubscribe = True
        staff_user.save(update_fields=["global_unsubscribe"])
        ticket_orm = Ticket.objects.create(
            title="Assign unsub test",
            description="Testing assign unsub",
            pathway="issue",
            requester=user,
            organization=org,
            reference_number=_next_ref(),
        )
        updated_ticket = tickets_repo.update_ticket(
            ticket_orm.pk, {"assignee_id": staff_user.id}
        )
        send_notification(
            event_type="ticket_assigned",
            ticket=updated_ticket,
            assignee_id=staff_user.id,
            assignee_name=staff_user.get_full_name(),
        )
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == ["tickets@example.com"]


# ─────────────────────────────────────────────────────────────────────
# status_changed
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestStatusChangedNotification:

    @_EMAIL_SETTINGS
    def test_sends_to_requester_participants_and_staff(self, user, org):
        ticket_orm = Ticket.objects.create(
            title="Status change test",
            description="Testing status change",
            pathway="issue",
            requester=user,
            organization=org,
            reference_number=_next_ref(),
        )
        TicketParticipant.objects.create(
            ticket=ticket_orm,
            email="participant@example.com",
            role="cc",
        )
        ticket_orm = Ticket.objects.select_related(
            "requester", "organization", "assignee"
        ).get(pk=ticket_orm.pk)
        ticket = ticket_to_dto(ticket_orm)
        send_notification(
            event_type="status_changed",
            ticket=ticket,
            old_status="new",
            new_status="triaged",
        )
        assert len(mail.outbox) == 3
        to_addrs = {msg.to[0] for msg in mail.outbox}
        assert "tickets@example.com" in to_addrs
        assert user.email in to_addrs
        assert "participant@example.com" in to_addrs

    @_EMAIL_SETTINGS
    def test_inactive_participant_excluded(self, user, org):
        ticket_orm = Ticket.objects.create(
            title="Inactive participant test",
            description="Testing inactive participant",
            pathway="issue",
            requester=user,
            organization=org,
            reference_number=_next_ref(),
        )
        TicketParticipant.objects.create(
            ticket=ticket_orm,
            email="inactive@example.com",
            role="cc",
            is_active=False,
        )
        ticket_orm = Ticket.objects.select_related(
            "requester", "organization", "assignee"
        ).get(pk=ticket_orm.pk)
        ticket = ticket_to_dto(ticket_orm)
        send_notification(
            event_type="status_changed",
            ticket=ticket,
            old_status="new",
            new_status="triaged",
        )
        assert len(mail.outbox) == 2
        to_addrs = {msg.to[0] for msg in mail.outbox}
        assert "inactive@example.com" not in to_addrs

    @_EMAIL_SETTINGS
    def test_assigned_staff_included(self, user, org, staff_user):
        ticket_orm = Ticket.objects.create(
            title="Staff included test",
            description="Testing staff included",
            pathway="issue",
            requester=user,
            organization=org,
            assignee=staff_user,
            reference_number=_next_ref(),
        )
        ticket_orm = Ticket.objects.select_related(
            "requester", "organization", "assignee"
        ).get(pk=ticket_orm.pk)
        ticket = ticket_to_dto(ticket_orm)
        send_notification(
            event_type="status_changed",
            ticket=ticket,
            old_status="triaged",
            new_status="in_progress",
        )
        to_addrs = {msg.to[0] for msg in mail.outbox}
        assert staff_user.email in to_addrs

    @_EMAIL_SETTINGS
    def test_deduplicates_emails(self, user, org):
        """Requester email = participant email should not produce duplicate."""
        ticket_orm = Ticket.objects.create(
            title="Dedup test",
            description="Testing deduplication",
            pathway="issue",
            requester=user,
            organization=org,
            reference_number=_next_ref(),
        )
        TicketParticipant.objects.create(
            ticket=ticket_orm,
            email=user.email,
            role="cc",
        )
        ticket_orm = Ticket.objects.select_related(
            "requester", "organization", "assignee"
        ).get(pk=ticket_orm.pk)
        ticket = ticket_to_dto(ticket_orm)
        send_notification(
            event_type="status_changed",
            ticket=ticket,
            old_status="new",
            new_status="triaged",
        )
        # Should be 2 emails: staff + requester (not 3 with duplicate)
        assert len(mail.outbox) == 2
        to_addrs = [msg.to[0] for msg in mail.outbox]
        assert to_addrs.count(user.email) == 1


# ─────────────────────────────────────────────────────────────────────
# ticket_resolved
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestResolvedNotification:

    @_EMAIL_SETTINGS
    def test_uses_ticket_resolved_event_type(self, user, org):
        ticket = _make_ticket(user, org)
        send_notification(
            event_type="ticket_resolved",
            ticket=ticket,
            old_status="in_progress",
            new_status="resolved",
        )
        assert len(mail.outbox) >= 1
        subjects = [msg.subject for msg in mail.outbox]
        assert any("resolved" in s.lower() for s in subjects)


# ─────────────────────────────────────────────────────────────────────

class TestFireAndForget:

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST_PASSWORD="test-key",
        SITE_URL="https://support.example.com",
        STAFF_NOTIFICATION_EMAIL="tickets@example.com",
        DEBUG=False,
    )
    def test_adapter_failure_does_not_raise(self, user, org):
        ticket = _make_ticket(user, org)
        with patch(
            "tickets.notification_dispatch.get_notifications_adapter"
        ) as mock_factory:
            mock_factory.return_value.send.side_effect = RuntimeError("SMTP down")
            # Should not raise
            send_notification(event_type="ticket_created", ticket=ticket)

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST_PASSWORD="test-key",
        SITE_URL="https://support.example.com",
        STAFF_NOTIFICATION_EMAIL="tickets@example.com",
        DEBUG=False,
    )
    def test_adapter_failure_logs_error(self, user, org, caplog):
        ticket = _make_ticket(user, org)
        with patch(
            "tickets.notification_dispatch.get_notifications_adapter"
        ) as mock_factory:
            mock_factory.return_value.send.side_effect = RuntimeError("SMTP down")
            with caplog.at_level(logging.ERROR, logger="tickets.notification_dispatch"):
                send_notification(event_type="ticket_created", ticket=ticket)
        assert "Failed to send" in caplog.text


# ─────────────────────────────────────────────────────────────────────
# Repo functions: list_org_admins, get_global_unsubscribe_set
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestRepoFunctions:

    def test_list_org_admins_returns_active_admins(self, org):
        admin = User.objects.create_user(
            email="admin_repo_test@testcorp.example.com",
            password="testpass123",
            first_name="Admin",
            last_name="RepoTest",
            organization=org,
            is_org_admin=True,
        )
        admins = users_repo.list_org_admins(org.id)
        admin_ids = {a.id for a in admins}
        assert admin.id in admin_ids

    def test_list_org_admins_excludes_inactive(self, org):
        inactive_admin = User.objects.create_user(
            email="inactive_admin_repo@testcorp.example.com",
            password="testpass123",
            first_name="Inactive",
            last_name="Admin",
            organization=org,
            is_org_admin=True,
            is_active=False,
        )
        admins = users_repo.list_org_admins(org.id)
        admin_ids = {a.id for a in admins}
        assert inactive_admin.id not in admin_ids

    def test_get_global_unsubscribe_set(self, org):
        u1 = User.objects.create_user(
            email="unsub1@testcorp.example.com",
            password="testpass123",
            organization=org,
            global_unsubscribe=True,
        )
        u2 = User.objects.create_user(
            email="unsub2@testcorp.example.com",
            password="testpass123",
            organization=org,
            global_unsubscribe=False,
        )
        result = users_repo.get_global_unsubscribe_set([u1.id, u2.id])
        assert result == {u1.id}

    def test_get_global_unsubscribe_set_empty_input(self):
        result = users_repo.get_global_unsubscribe_set([])
        assert result == set()


# ─────────────────────────────────────────────────────────────────────
# Assignee email on TicketDetail
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestAssigneeEmail:

    def test_ticket_detail_has_assignee_email(self, user, org, staff_user):
        ticket_orm = Ticket.objects.create(
            title="Assignee email test",
            description="Testing assignee email field",
            pathway="issue",
            requester=user,
            organization=org,
            assignee=staff_user,
            reference_number=_next_ref(),
        )
        ticket = tickets_repo.get_ticket(ticket_orm.pk)
        assert ticket.assignee_email == staff_user.email

    def test_ticket_detail_no_assignee_has_empty_email(self, user, org):
        ticket_orm = Ticket.objects.create(
            title="No assignee test",
            description="Testing no assignee",
            pathway="issue",
            requester=user,
            organization=org,
            reference_number=_next_ref(),
        )
        ticket = tickets_repo.get_ticket(ticket_orm.pk)
        assert ticket.assignee_email == ""
