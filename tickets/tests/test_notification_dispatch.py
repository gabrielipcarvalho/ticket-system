"""
Pure unit tests for notification_dispatch helper functions.

No database access required — tests URL builders and staff recipient factory.
"""

import uuid

from django.test import override_settings

from tickets.notification_dispatch import (
    _build_global_unsubscribe_url,
    _build_per_ticket_unsubscribe_url,
    _build_ticket_reference,
    _build_ticket_url,
    _make_staff_recipient,
)


class TestBuildTicketUrl:

    @override_settings(SITE_URL="http://test.example.com")
    def test_formats_url_correctly(self):
        url = _build_ticket_url(12345678)
        assert url == "http://test.example.com/tickets/detail/12345678/"

    @override_settings(SITE_URL="http://test.example.com")
    def test_pads_short_reference(self):
        url = _build_ticket_url(42)
        assert url == "http://test.example.com/tickets/detail/00000042/"


class TestBuildTicketReference:

    def test_returns_formatted_reference(self):
        ref = _build_ticket_reference(12345678)
        assert ref == "TK-12345678"

    def test_pads_short_number(self):
        ref = _build_ticket_reference(42)
        assert ref == "TK-00000042"


class TestBuildPerTicketUnsubscribeUrl:

    @override_settings(SITE_URL="http://test.example.com")
    def test_contains_token_uuid(self):
        token = uuid.uuid4()
        url = _build_per_ticket_unsubscribe_url(token)
        assert str(token) in url
        assert url.startswith("http://test.example.com/notifications/unsubscribe/")
        assert url.endswith("/")


class TestBuildGlobalUnsubscribeUrl:

    @override_settings(SITE_URL="http://test.example.com")
    def test_contains_signed_token(self):
        user_id = uuid.uuid4()
        url = _build_global_unsubscribe_url(user_id)
        assert url.startswith("http://test.example.com/notifications/unsubscribe/global/")
        assert url.endswith("/")
        # The URL should contain something between global/ and the trailing /
        path_after_global = url.split("/global/")[1].rstrip("/")
        assert len(path_after_global) > 0


class TestMakeStaffRecipient:

    @override_settings(STAFF_NOTIFICATION_EMAIL="test-staff@example.com")
    def test_uses_staff_notification_email(self):
        recipient = _make_staff_recipient()
        assert recipient.email == "test-staff@example.com"
        assert recipient.name == "Support Portal"
        assert recipient.unsubscribe_url == ""
