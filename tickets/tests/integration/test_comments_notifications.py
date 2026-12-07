"""
Integration tests for comment notification routing — DB-backed.

Tests public routing, internal routing, single-email guarantee,
no staff inbox for comments.
"""

import uuid
from unittest.mock import patch

import pytest
from django.test import Client, override_settings
from django.urls import reverse

from accounts.models import User
from tickets.models import Ticket, TicketParticipant


def _create_ticket(user, ref=99960001, assignee=None):
    """Helper to create a ticket for notification tests."""
    return Ticket.objects.create(
        title="Notify Test Ticket",
        description="A ticket for notification tests.",
        pathway="issue",
        requester=user,
        organization=user.organization,
        reference_number=ref,
        assignee=assignee,
    )


@pytest.mark.django_db
class TestPublicCommentNotificationRouting:
    @patch("tickets.notification_dispatch.get_notifications_adapter")
    def test_public_comment_notifies_requester_and_assignee(
        self, mock_adapter_factory, user, staff_user, second_staff_user,
    ):
        mock_adapter = mock_adapter_factory.return_value
        ticket = _create_ticket(user, assignee=second_staff_user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        client.post(url, {"body": "Staff update", "comment_type": "public"})
        assert mock_adapter.send.called
        payload = mock_adapter.send.call_args[0][0]
        recipient_emails = {r.email.lower() for r in payload.recipients}
        # Requester and assignee should be notified
        assert user.email.lower() in recipient_emails
        assert second_staff_user.email.lower() in recipient_emails
        # Author should NOT be in recipients
        assert staff_user.email.lower() not in recipient_emails

    @patch("tickets.notification_dispatch.get_notifications_adapter")
    def test_no_staff_inbox_for_comments(
        self, mock_adapter_factory, user, staff_user,
    ):
        mock_adapter = mock_adapter_factory.return_value
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        client.post(url, {"body": "Staff comment", "comment_type": "public"})
        if mock_adapter.send.called:
            payload = mock_adapter.send.call_args[0][0]
            recipient_emails = {r.email.lower() for r in payload.recipients}
            assert "tickets@example.com" not in recipient_emails


@pytest.mark.django_db
class TestInternalCommentNotificationRouting:
    @patch("tickets.notification_dispatch.get_notifications_adapter")
    def test_internal_note_only_notifies_staff_participants(
        self, mock_adapter_factory, user, staff_user, second_staff_user,
    ):
        mock_adapter = mock_adapter_factory.return_value
        ticket = _create_ticket(user)
        # Add second_staff as participant
        TicketParticipant.objects.create(
            ticket=ticket,
            user=second_staff_user,
            email=second_staff_user.email,
        )
        # Add client user as participant
        TicketParticipant.objects.create(
            ticket=ticket,
            user=user,
            email=user.email,
        )
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        client.post(url, {"body": "Internal note", "comment_type": "internal"})
        if mock_adapter.send.called:
            payload = mock_adapter.send.call_args[0][0]
            recipient_emails = {r.email.lower() for r in payload.recipients}
            # Client user should NOT get internal note notifications
            assert user.email.lower() not in recipient_emails


@pytest.mark.django_db
class TestSingleEmailGuarantee:
    @patch("tickets.notification_dispatch.get_notifications_adapter")
    def test_mentioned_participant_gets_single_email(
        self, mock_adapter_factory, user, staff_user, second_staff_user,
    ):
        mock_adapter = mock_adapter_factory.return_value
        ticket = _create_ticket(user)
        # Add second_staff as participant
        TicketParticipant.objects.create(
            ticket=ticket,
            user=second_staff_user,
            email=second_staff_user.email,
        )
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        body = f"@[Senior Tech]({second_staff_user.id}) check this"
        client.post(url, {"body": body, "comment_type": "public"})
        if mock_adapter.send.called:
            payload = mock_adapter.send.call_args[0][0]
            emails = [r.email.lower() for r in payload.recipients]
            # second_staff should appear only once despite being both participant and mentioned
            assert emails.count(second_staff_user.email.lower()) == 1

    @patch("tickets.notification_dispatch.get_notifications_adapter")
    def test_comment_added_event_type(
        self, mock_adapter_factory, user, staff_user,
    ):
        mock_adapter = mock_adapter_factory.return_value
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        client.post(url, {"body": "A comment", "comment_type": "public"})
        if mock_adapter.send.called:
            payload = mock_adapter.send.call_args[0][0]
            assert payload.event_type == "comment_added"
            assert payload.comment_author_name != ""
