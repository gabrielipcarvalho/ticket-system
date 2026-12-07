"""Branding: BRAND_* settings reach templates, notification emails and password-reset emails."""

import pytest
from django.core import mail
from django.test import override_settings
from django.urls import reverse

from config.branding import get_brand_context
from config.settings.base import env_list
from tickets.adapters.notifications import SendGridNotificationsAdapter
from tickets.types.notification_dto import NotificationPayload, NotificationRecipient

_CUSTOM_BRAND = override_settings(
    BRAND_SITE_NAME="Zeta Helpdesk",
    BRAND_COMPANY_NAME="Zeta Industries",
    BRAND_PRODUCT_NAME="Zeta Product",
    BRAND_TAGLINE="Help that ships.",
    BRAND_SUPPORT_EMAIL="help@zeta.example.com",
    BRAND_LOGO_PATH="img/brand-logo.svg",
    BRAND_FAVICON_PATH="img/brand-logo.svg",
)

_DEFAULT_PLACEHOLDERS = ("Support Portal", "Example Co", "Example App")


class TestBrandContext:
    @_CUSTOM_BRAND
    def test_get_brand_context_reads_settings(self):
        brand = get_brand_context()
        assert brand == {
            "site_name": "Zeta Helpdesk",
            "company_name": "Zeta Industries",
            "product_name": "Zeta Product",
            "tagline": "Help that ships.",
            "support_email": "help@zeta.example.com",
            "logo_path": "img/brand-logo.svg",
            "favicon_path": "img/brand-logo.svg",
        }

    def test_env_list_parses_comma_separated_values(self, monkeypatch):
        monkeypatch.setenv("TS_TEST_LIST", " a@example.com, ,b@example.com ")
        assert env_list("TS_TEST_LIST") == ["a@example.com", "b@example.com"]

    def test_env_list_default_and_missing(self, monkeypatch):
        monkeypatch.delenv("TS_TEST_LIST", raising=False)
        assert env_list("TS_TEST_LIST") == []
        assert env_list("TS_TEST_LIST", "support") == ["support"]


@pytest.mark.django_db
class TestBrandInPages:
    @_CUSTOM_BRAND
    @pytest.mark.parametrize("url_name", ["landing", "login", "workspace_entry", "password_reset"])
    def test_public_pages_use_configured_brand_only(self, client, url_name):
        content = client.get(reverse(url_name)).content.decode()
        assert "Zeta Helpdesk" in content
        for placeholder in _DEFAULT_PLACEHOLDERS:
            assert placeholder not in content, f"hard-coded '{placeholder}' on {url_name}"

    @_CUSTOM_BRAND
    def test_portal_shell_uses_configured_brand(self, authenticated_client):
        content = authenticated_client.get(reverse("ticket_list")).content.decode()
        assert "Zeta Helpdesk" in content
        assert "Zeta Industries" in content
        for placeholder in _DEFAULT_PLACEHOLDERS:
            assert placeholder not in content


@pytest.mark.django_db
class TestBrandInEmails:
    @_CUSTOM_BRAND
    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_notification_email_uses_configured_brand(self):
        payload = NotificationPayload(
            event_type="ticket_created",
            ticket_reference="TK-00000042",
            ticket_title="Printer on fire",
            ticket_url="https://support.example.com/tickets/detail/42/",
            requester_name="Alice Test",
            requester_email="alice@example.com",
            recipients=[NotificationRecipient(email="alice@example.com", name="Alice")],
        )
        SendGridNotificationsAdapter().send(payload)
        msg = mail.outbox[0]
        html, _ = msg.alternatives[0]
        assert "Zeta Helpdesk" in msg.body
        assert "Zeta Helpdesk" in html
        assert "Support Portal" not in html

    @_CUSTOM_BRAND
    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_password_reset_email_uses_configured_brand(self, client, user):
        client.post(reverse("password_reset"), {"email": user.email})
        assert len(mail.outbox) == 1
        msg = mail.outbox[0]
        assert "Zeta Helpdesk" in msg.subject
        assert "Zeta Helpdesk" in msg.body
        assert "Support Portal" not in msg.body
