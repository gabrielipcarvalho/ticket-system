"""
Integration tests for AI triage views:
- Ticket creation with mock adapter
- Ticket creation survives triage failure
- AI accept applies classification
- AI accept requires staff
- AI accept with null triage shows error
- Reanalyze updates triage
- Reanalyze requires staff
- Reanalyze handles failure
"""

from unittest.mock import patch

import pytest
from django.urls import reverse

from tickets.adapters.ai_triage import MockTriageAdapter, NoOpTriageAdapter
from tickets.models import EventLog, Ticket
from tickets.tests.integration.test_views import INTAKE_V2_DEFAULTS


@pytest.mark.django_db
class TestTicketCreationWithAiTriage:

    def test_creation_with_mock_adapter_populates_ai_triage(self, authenticated_client):
        """When mock adapter is active, ai_triage JSONField is populated on creation."""
        with patch(
            "tickets.views.get_triage_adapter",
            return_value=MockTriageAdapter(),
        ):
            data = {
                "title": "Mock AI test ticket",
                "description": "This ticket should have AI triage data populated from the mock adapter.",
                **INTAKE_V2_DEFAULTS,
            }
            response = authenticated_client.post(
                reverse("ticket_intake", args=["issue"]), data
            )
            assert response.status_code == 302
            ticket = Ticket.objects.get(title="Mock AI test ticket")
            assert ticket.ai_triage is not None
            assert ticket.ai_triage["classification"]["category"] == "product_bug"
            assert ticket.ai_triage["classification"]["subcategory"] == "ui_frontend"

    def test_creation_survives_triage_failure(self, authenticated_client):
        """Ticket creation succeeds even when AI triage adapter raises an exception."""
        def exploding_adapter():
            adapter = NoOpTriageAdapter()
            original = adapter.analyze
            def boom(inp):
                raise RuntimeError("AI triage exploded")
            adapter.analyze = boom
            return adapter

        with patch(
            "tickets.views.get_triage_adapter",
            return_value=exploding_adapter(),
        ):
            data = {
                "title": "Survives triage failure",
                "description": "This ticket should be created even though AI triage fails.",
                **INTAKE_V2_DEFAULTS,
            }
            response = authenticated_client.post(
                reverse("ticket_intake", args=["issue"]), data
            )
            assert response.status_code == 302
            assert Ticket.objects.filter(title="Survives triage failure").exists()


@pytest.mark.django_db
class TestAiAcceptView:

    def _create_ticket_with_ai(self, client):
        """Helper to create a ticket with mock AI triage data."""
        with patch(
            "tickets.views.get_triage_adapter",
            return_value=MockTriageAdapter(),
        ):
            client.post(
                reverse("ticket_intake", args=["issue"]),
                {
                    "title": "AI accept test ticket",
                    "description": "This ticket will have its AI triage suggestions accepted.",
                    **INTAKE_V2_DEFAULTS,
                },
            )
        return Ticket.objects.get(title="AI accept test ticket")

    def test_accept_applies_classification(self, staff_authenticated_client, staff_user):
        """Accepting AI suggestions applies category, subcategory, urgency."""
        ticket = self._create_ticket_with_ai(staff_authenticated_client)
        assert ticket.ai_triage is not None

        response = staff_authenticated_client.post(
            reverse("ticket_ai_accept", args=[ticket.reference_number])
        )
        assert response.status_code == 302

        ticket.refresh_from_db()
        assert ticket.category == "product_bug"
        assert ticket.subcategory == "ui_frontend"
        assert ticket.urgency == "medium"

        # Verify event log
        event = EventLog.objects.filter(
            ticket=ticket, action="classified"
        ).first()
        assert event is not None
        assert event.metadata["classification_method"] == "ai_accepted"

    def test_accept_requires_staff(self, authenticated_client):
        """Non-staff users cannot accept AI suggestions."""
        # Create ticket as regular user
        with patch(
            "tickets.views.get_triage_adapter",
            return_value=MockTriageAdapter(),
        ):
            authenticated_client.post(
                reverse("ticket_intake", args=["issue"]),
                {
                    "title": "Accept requires staff test",
                    "description": "Non-staff should not be able to accept AI suggestions.",
                    **INTAKE_V2_DEFAULTS,
                },
            )
        ticket = Ticket.objects.get(title="Accept requires staff test")

        response = authenticated_client.post(
            reverse("ticket_ai_accept", args=[ticket.reference_number])
        )
        assert response.status_code == 403

    def test_ai_accept_auto_triages_new_ticket(self, staff_authenticated_client, staff_user):
        """Accepting AI on a NEW ticket also transitions it to TRIAGED."""
        ticket = self._create_ticket_with_ai(staff_authenticated_client)
        assert ticket.status == "new"

        response = staff_authenticated_client.post(
            reverse("ticket_ai_accept", args=[ticket.reference_number])
        )
        assert response.status_code == 302

        ticket.refresh_from_db()
        assert ticket.status == "triaged"
        assert ticket.triaged_at is not None

        # Verify both events logged: classified + transitioned
        classified = EventLog.objects.filter(ticket=ticket, action="classified").count()
        transitioned = EventLog.objects.filter(ticket=ticket, action="transitioned").count()
        assert classified == 1
        assert transitioned == 1

    def test_ai_accept_does_not_change_status_if_already_triaged(self, staff_authenticated_client, staff_user):
        """Accepting AI on a TRIAGED ticket does NOT change status."""
        ticket = self._create_ticket_with_ai(staff_authenticated_client)
        Ticket.objects.filter(pk=ticket.pk).update(status="triaged")

        response = staff_authenticated_client.post(
            reverse("ticket_ai_accept", args=[ticket.reference_number])
        )
        assert response.status_code == 302

        ticket.refresh_from_db()
        assert ticket.status == "triaged"
        # Only classified event, no transitioned event
        transitioned = EventLog.objects.filter(ticket=ticket, action="transitioned").count()
        assert transitioned == 0

    def test_accept_with_null_triage_shows_error(self, staff_authenticated_client):
        """Accepting when no AI triage data exists shows error message."""
        # Create ticket without AI triage
        staff_authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {
                "title": "No triage accept test",
                "description": "This ticket has no AI triage data to accept.",
                **INTAKE_V2_DEFAULTS,
            },
        )
        ticket = Ticket.objects.get(title="No triage accept test")
        assert ticket.ai_triage is None

        response = staff_authenticated_client.post(
            reverse("ticket_ai_accept", args=[ticket.reference_number]),
            follow=True,
        )
        assert response.status_code == 200
        content = response.content.decode()
        assert "No AI triage data available" in content


@pytest.mark.django_db
class TestReanalyzeView:

    def test_reanalyze_updates_triage(self, staff_authenticated_client):
        """Re-analyzing with mock adapter updates ai_triage on the ticket."""
        # Create ticket without AI triage
        staff_authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {
                "title": "Reanalyze test ticket",
                "description": "This ticket will be re-analyzed by the mock AI adapter.",
                **INTAKE_V2_DEFAULTS,
            },
        )
        ticket = Ticket.objects.get(title="Reanalyze test ticket")
        assert ticket.ai_triage is None

        with patch(
            "tickets.views.get_triage_adapter",
            return_value=MockTriageAdapter(),
        ):
            response = staff_authenticated_client.post(
                reverse("ticket_reanalyze", args=[ticket.reference_number])
            )
        assert response.status_code == 302

        ticket.refresh_from_db()
        assert ticket.ai_triage is not None
        assert ticket.ai_triage["classification"]["category"] == "product_bug"

        # Verify event log
        event = EventLog.objects.filter(
            ticket=ticket, action="ai_reanalysis"
        ).first()
        assert event is not None

    def test_reanalyze_requires_staff(self, authenticated_client):
        """Non-staff users cannot re-analyze tickets."""
        authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {
                "title": "Reanalyze requires staff test",
                "description": "Non-staff should not be able to trigger AI re-analysis.",
                **INTAKE_V2_DEFAULTS,
            },
        )
        ticket = Ticket.objects.get(title="Reanalyze requires staff test")

        response = authenticated_client.post(
            reverse("ticket_reanalyze", args=[ticket.reference_number])
        )
        assert response.status_code == 403

    def test_reanalyze_handles_failure(self, staff_authenticated_client):
        """Re-analysis failure shows error message without crashing."""
        staff_authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {
                "title": "Reanalyze failure test",
                "description": "This ticket re-analysis will fail gracefully.",
                **INTAKE_V2_DEFAULTS,
            },
        )
        ticket = Ticket.objects.get(title="Reanalyze failure test")

        def raise_error():
            raise RuntimeError("Provider down")

        with patch(
            "tickets.views.get_triage_adapter",
            side_effect=raise_error,
        ):
            response = staff_authenticated_client.post(
                reverse("ticket_reanalyze", args=[ticket.reference_number]),
                follow=True,
            )
        assert response.status_code == 200
        content = response.content.decode()
        assert "failed" in content.lower()
