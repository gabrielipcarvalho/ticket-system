"""
Intake v2 regression tests — legacy compatibility guarantees.

These tests verify that tickets created BEFORE the Intake v2 sprint
(i.e. without the 5 new structured-context fields) continue to render
and function without error.
"""

import secrets

import pytest
from django.urls import reverse

from tickets.models import Ticket


@pytest.mark.django_db
class TestLegacyTicketRegression:

    def test_legacy_ticket_detail_renders_without_error(self, authenticated_client, user):
        """A ticket with empty strings on all 5 new fields renders detail page cleanly."""
        ticket = Ticket.objects.create(
            reference_number=secrets.randbelow(90_000_000) + 10_000_000,
            title="Legacy ticket without intake v2 fields",
            description="This ticket was created before the Intake v2 sprint.",
            pathway="issue",
            service_line="",
            status="new",
            urgency="unset",
            requester=user,
            organization=user.organization,
            opened_on_behalf=False,
        )
        response = authenticated_client.get(reverse("ticket_detail", args=[ticket.reference_number]))
        assert response.status_code == 200
        html = response.content.decode()
        assert "Reporter's context" not in html
