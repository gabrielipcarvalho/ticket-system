"""
Integration tests for the M7 notifications infrastructure.

Covers: SendGrid adapter, Console adapter, factory, repo functions,
and unsubscribe views.
"""

import uuid

import pytest
from django.core import mail, signing
from django.test import override_settings

from tickets.adapters.notifications import (
    ConsoleNotificationsAdapter,
    SendGridNotificationsAdapter,
    get_notifications_adapter,
)
from tickets.models import Ticket, TicketParticipant
from tickets.repos import participants_repo, users_repo
from tickets.repos.errors import NotFoundError
from tickets.types.notification_dto import NotificationPayload, NotificationRecipient


# ─────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────


def _make_payload(**overrides):
    """Build a valid NotificationPayload with sensible defaults."""
    defaults = {
        "event_type": "ticket_created",
        "ticket_reference": "TK-00000042",
        "ticket_title": "Test ticket title",
        "ticket_url": "https://support.example.com/tickets/detail/42/",
        "requester_name": "Alice Test",
        "requester_email": "alice@example.com",
        "recipients": [
            NotificationRecipient(
                email="alice@example.com",
                name="Alice",
                unsubscribe_url="https://support.example.com/notifications/unsubscribe/fake-token/",
            ),
        ],
    }
    defaults.update(overrides)
    return NotificationPayload(**defaults)


# ─────────────────────────────────────────────────────────────────────
# Console adapter tests
# ─────────────────────────────────────────────────────────────────────


class TestConsoleNotificationsAdapter:

    def test_send_logs_event_type(self, caplog):
        import logging

        with caplog.at_level(logging.INFO, logger="tickets.adapters.notifications"):
            adapter = ConsoleNotificationsAdapter()
            adapter.send(_make_payload())
        assert "ticket_created" in caplog.text
        assert "TK-00000042" in caplog.text
        assert "alice@example.com" in caplog.text


# ─────────────────────────────────────────────────────────────────────
# SendGrid adapter tests
# ─────────────────────────────────────────────────────────────────────


_SENDGRID_SETTINGS = override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="Support Portal <noreply@example.com>",
)


class TestSendGridNotificationsAdapter:

    @_SENDGRID_SETTINGS
    def test_send_creates_email_in_outbox(self):
        adapter = SendGridNotificationsAdapter()
        adapter.send(_make_payload())
        assert len(mail.outbox) == 1

    @_SENDGRID_SETTINGS
    def test_html_alternative_present(self):
        adapter = SendGridNotificationsAdapter()
        adapter.send(_make_payload())
        msg = mail.outbox[0]
        assert len(msg.alternatives) == 1
        html_content, mime = msg.alternatives[0]
        assert mime == "text/html"
        assert "Support Portal" in html_content

    @_SENDGRID_SETTINGS
    def test_from_address_correct(self):
        adapter = SendGridNotificationsAdapter()
        adapter.send(_make_payload())
        msg = mail.outbox[0]
        assert msg.from_email == "Support Portal <noreply@example.com>"

    @_SENDGRID_SETTINGS
    def test_subject_contains_reference(self):
        adapter = SendGridNotificationsAdapter()
        adapter.send(_make_payload())
        msg = mail.outbox[0]
        assert "TK-00000042" in msg.subject

    @_SENDGRID_SETTINGS
    def test_body_contains_unsubscribe_url(self):
        adapter = SendGridNotificationsAdapter()
        adapter.send(_make_payload())
        msg = mail.outbox[0]
        assert "unsubscribe" in msg.body.lower()

    @_SENDGRID_SETTINGS
    def test_multiple_recipients_sends_multiple_emails(self):
        adapter = SendGridNotificationsAdapter()
        payload = _make_payload(recipients=[
            NotificationRecipient(email="a@example.com", name="A"),
            NotificationRecipient(email="b@example.com", name="B"),
            NotificationRecipient(email="c@example.com", name="C"),
        ])
        adapter.send(payload)
        assert len(mail.outbox) == 3
        to_addrs = {msg.to[0] for msg in mail.outbox}
        assert to_addrs == {"a@example.com", "b@example.com", "c@example.com"}

    @_SENDGRID_SETTINGS
    def test_empty_recipients_sends_no_email(self):
        adapter = SendGridNotificationsAdapter()
        payload = _make_payload(recipients=[])
        adapter.send(payload)
        assert len(mail.outbox) == 0

    @_SENDGRID_SETTINGS
    def test_ticket_assigned_subject(self):
        adapter = SendGridNotificationsAdapter()
        adapter.send(_make_payload(
            event_type="ticket_assigned",
            assignee_name="Bob Staff",
        ))
        msg = mail.outbox[0]
        assert "Assigned to Bob Staff" in msg.subject

    @_SENDGRID_SETTINGS
    def test_status_changed_subject(self):
        adapter = SendGridNotificationsAdapter()
        adapter.send(_make_payload(
            event_type="status_changed",
            old_status="new",
            new_status="triaged",
        ))
        msg = mail.outbox[0]
        assert "Status updated: triaged" in msg.subject

    @_SENDGRID_SETTINGS
    def test_on_behalf_created_subject(self):
        adapter = SendGridNotificationsAdapter()
        adapter.send(_make_payload(
            event_type="on_behalf_created",
            organization_name="Test Corp",
        ))
        msg = mail.outbox[0]
        assert "on behalf of Test Corp" in msg.subject

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="Support Portal <noreply@example.com>",
        DEBUG=False,
    )
    def test_send_failure_continues_to_next_recipient(self, caplog):
        """If one recipient fails, the rest should still be sent."""
        from unittest.mock import patch
        import logging
        import smtplib

        adapter = SendGridNotificationsAdapter()
        payload = _make_payload(recipients=[
            NotificationRecipient(email="fail@example.com", name="Fail"),
            NotificationRecipient(email="success@example.com", name="Success"),
        ])

        original_send = mail.EmailMessage.send
        call_count = 0

        def mock_send(self_msg, fail_silently=False):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise smtplib.SMTPException("Connection refused")
            return original_send(self_msg, fail_silently=fail_silently)

        with patch.object(mail.EmailMessage, "send", mock_send):
            with caplog.at_level(logging.ERROR, logger="tickets.adapters.notifications"):
                adapter.send(payload)

        # First recipient failed, second succeeded
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == ["success@example.com"]
        assert "Failed to send" in caplog.text
        assert "fail@example.com" in caplog.text

    @_SENDGRID_SETTINGS
    def test_html_body_contains_ticket_url(self):
        adapter = SendGridNotificationsAdapter()
        adapter.send(_make_payload())
        msg = mail.outbox[0]
        html_content = msg.alternatives[0][0]
        assert "https://support.example.com/tickets/detail/42/" in html_content

    @_SENDGRID_SETTINGS
    def test_list_unsubscribe_header_when_url_present(self):
        adapter = SendGridNotificationsAdapter()
        adapter.send(_make_payload())
        msg = mail.outbox[0]
        assert "List-Unsubscribe" in msg.extra_headers
        assert "unsubscribe" in msg.extra_headers["List-Unsubscribe"]

    @_SENDGRID_SETTINGS
    def test_no_list_unsubscribe_for_recipient_without_url(self):
        adapter = SendGridNotificationsAdapter()
        payload = _make_payload(recipients=[
            NotificationRecipient(email="tickets@example.com", name="Staff"),
        ])
        adapter.send(payload)
        msg = mail.outbox[0]
        assert "List-Unsubscribe" not in msg.extra_headers

    @_SENDGRID_SETTINGS
    def test_html_body_contains_preheader(self):
        adapter = SendGridNotificationsAdapter()
        adapter.send(_make_payload())
        msg = mail.outbox[0]
        html_content = msg.alternatives[0][0]
        assert "has been submitted" in html_content


# ─────────────────────────────────────────────────────────────────────
# Factory tests
# ─────────────────────────────────────────────────────────────────────


class TestNotificationsFactory:

    def test_no_password_returns_console(self, settings):
        settings.EMAIL_HOST_PASSWORD = ""
        adapter = get_notifications_adapter()
        assert isinstance(adapter, ConsoleNotificationsAdapter)

    def test_with_password_returns_sendgrid(self, settings):
        settings.EMAIL_HOST_PASSWORD = "SG.test-key"
        adapter = get_notifications_adapter()
        assert isinstance(adapter, SendGridNotificationsAdapter)


# ─────────────────────────────────────────────────────────────────────
# Participant deactivation repo tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestParticipantDeactivation:

    @pytest.fixture
    def ticket(self, user, org):
        return Ticket.objects.create(
            title="Test ticket",
            description="A test ticket for participant tests",
            pathway="issue",
            requester=user,
            organization=org,
            reference_number=99000001,
        )

    @pytest.fixture
    def participant(self, ticket, user):
        return TicketParticipant.objects.create(
            ticket=ticket,
            user=user,
            email=user.email,
            role="cc",
        )

    def test_deactivate_by_token_works(self, participant):
        result = participants_repo.deactivate_participant_by_token(
            participant.notification_token
        )
        participant.refresh_from_db()
        assert participant.is_active is False
        assert result["ticket_reference"] == "TK-99000001"

    def test_deactivate_is_idempotent(self, participant):
        participants_repo.deactivate_participant_by_token(
            participant.notification_token
        )
        # Second call should not raise
        result = participants_repo.deactivate_participant_by_token(
            participant.notification_token
        )
        assert result["ticket_reference"] == "TK-99000001"

    def test_invalid_token_raises_not_found(self):
        with pytest.raises(NotFoundError):
            participants_repo.deactivate_participant_by_token(uuid.uuid4())


# ─────────────────────────────────────────────────────────────────────
# Global unsubscribe repo tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestGlobalUnsubscribe:

    def test_set_unsubscribe_true(self, user):
        users_repo.set_global_unsubscribe(user.id, unsubscribed=True)
        user.refresh_from_db()
        assert user.global_unsubscribe is True

    def test_set_unsubscribe_false(self, user):
        users_repo.set_global_unsubscribe(user.id, unsubscribed=True)
        users_repo.set_global_unsubscribe(user.id, unsubscribed=False)
        user.refresh_from_db()
        assert user.global_unsubscribe is False

    def test_invalid_user_raises_not_found(self):
        with pytest.raises(NotFoundError):
            users_repo.set_global_unsubscribe(uuid.uuid4(), unsubscribed=True)


# ─────────────────────────────────────────────────────────────────────
# Unsubscribe ticket view tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestUnsubscribeTicketView:

    @pytest.fixture
    def ticket(self, user, org):
        return Ticket.objects.create(
            title="View test ticket",
            description="A test ticket for view tests",
            pathway="issue",
            requester=user,
            organization=org,
            reference_number=99000002,
        )

    @pytest.fixture
    def participant(self, ticket, user):
        return TicketParticipant.objects.create(
            ticket=ticket,
            user=user,
            email=user.email,
            role="cc",
        )

    def test_get_shows_confirmation_without_unsubscribing(self, client, participant):
        """GET only renders a confirm form, so link scanners can't unsubscribe anyone."""
        url = f"/notifications/unsubscribe/{participant.notification_token}/"
        response = client.get(url)
        assert response.status_code == 200
        assert 'method="POST"' in response.content.decode()
        participant.refresh_from_db()
        assert participant.is_active is True

    def test_post_deactivates_participant(self, client, participant):
        url = f"/notifications/unsubscribe/{participant.notification_token}/"
        client.post(url)
        participant.refresh_from_db()
        assert participant.is_active is False

    def test_repeat_post_still_shows_success(self, client, participant):
        url = f"/notifications/unsubscribe/{participant.notification_token}/"
        client.post(url)
        response = client.post(url)
        assert response.status_code == 200
        assert "TK-99000002" in response.content.decode()

    def test_invalid_token_returns_404(self, client):
        fake_token = uuid.uuid4()
        url = f"/notifications/unsubscribe/{fake_token}/"
        response = client.get(url)
        assert response.status_code == 404

    def test_post_shows_ticket_reference(self, client, participant):
        url = f"/notifications/unsubscribe/{participant.notification_token}/"
        response = client.post(url)
        assert response.status_code == 200
        assert "TK-99000002" in response.content.decode()


# ─────────────────────────────────────────────────────────────────────
# Unsubscribe global view tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestUnsubscribeGlobalView:

    def test_get_confirms_then_post_sets_flag(self, client, user):
        token = signing.dumps(str(user.id), salt="global-unsubscribe")
        url = f"/notifications/unsubscribe/global/{token}/"
        response = client.get(url)
        assert response.status_code == 200
        user.refresh_from_db()
        assert user.global_unsubscribe is False

        response = client.post(url)
        assert response.status_code == 200
        assert "all email notifications" in response.content.decode()
        user.refresh_from_db()
        assert user.global_unsubscribe is True

    def test_invalid_signature_returns_404(self, client):
        url = "/notifications/unsubscribe/global/bad-token-value/"
        response = client.get(url)
        assert response.status_code == 404

    def test_tampered_token_returns_404(self, client, user):
        token = signing.dumps(str(user.id), salt="global-unsubscribe")
        tampered = token[:-4] + "XXXX"
        url = f"/notifications/unsubscribe/global/{tampered}/"
        response = client.get(url)
        assert response.status_code == 404

    def test_expired_token_returns_404(self, client, user):
        """Token older than 90 days should be rejected."""
        from unittest.mock import patch

        token = signing.dumps(str(user.id), salt="global-unsubscribe")
        url = f"/notifications/unsubscribe/global/{token}/"

        with patch("tickets.views.signing.loads", side_effect=signing.SignatureExpired("expired")):
            response = client.get(url)
        assert response.status_code == 404
        user.refresh_from_db()
        assert user.global_unsubscribe is False


# ─────────────────────────────────────────────────────────────────────
# Template rendering tests (parameterized, all 6 event types)
# ─────────────────────────────────────────────────────────────────────


@_SENDGRID_SETTINGS
@pytest.mark.parametrize("event_type,extra", [
    ("ticket_created", {}),
    ("ticket_assigned", {"assignee_name": "Staff Member"}),
    ("status_changed", {"old_status": "new", "new_status": "triaged"}),
    ("ticket_resolved", {}),
    ("on_behalf_created", {"organization_name": "Test Corp"}),
])
def test_all_templates_render_without_error(event_type, extra):
    adapter = SendGridNotificationsAdapter()
    adapter.send(_make_payload(event_type=event_type, **extra))
    assert len(mail.outbox) == 1
    msg = mail.outbox[0]
    assert len(msg.body) > 0
    assert len(msg.alternatives) == 1
