"""Integration tests for the check_sla management command."""

import logging
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from tickets.models import Ticket


@pytest.fixture
def _make_ticket(org, user):
    """Factory to create tickets with specific timestamps.

    Uses queryset.update() to override auto_now_add created_at.
    """
    _counter = [10000000]

    def _create(*, status="new", urgency="medium", created_at=None, triaged_at=None, resolved_at=None):
        now = timezone.now()
        _counter[0] += 1
        ticket = Ticket.objects.create(
            reference_number=_counter[0],
            title="Test ticket",
            description="Test description",
            pathway="issue",
            status=status,
            urgency=urgency,
            requester=user,
            organization=org,
            triaged_at=triaged_at,
            resolved_at=resolved_at,
        )
        # auto_now_add ignores passed values; use UPDATE to override
        if created_at is not None:
            Ticket.objects.filter(pk=ticket.pk).update(created_at=created_at)
            ticket.refresh_from_db()
        return ticket

    return _create


@pytest.mark.django_db
class TestCheckSlaCommand:
    def test_no_open_tickets(self):
        """Command runs cleanly when no open tickets exist."""
        out = StringIO()
        call_command("check_sla", stdout=out)
        output = out.getvalue()
        assert "0 ticket(s) checked" in output
        assert "0 breached" in output

    def test_breached_ticket_logged_at_warning(self, _make_ticket, caplog):
        """Breached ticket should produce a WARNING-level log."""
        _make_ticket(
            status="new",
            urgency="critical",
            created_at=timezone.now() - timedelta(hours=3),
        )
        out = StringIO()
        with caplog.at_level(logging.WARNING, logger="tickets.management.commands.check_sla"):
            call_command("check_sla", stdout=out)

        assert "1 breached" in out.getvalue()
        assert any("SLA BREACHED" in r.message for r in caplog.records)

    def test_at_risk_ticket_logged_at_info(self, _make_ticket, caplog):
        """At-risk ticket should produce an INFO-level log."""
        # Medium urgency: 12h first response limit, 80% = 9.6h
        _make_ticket(
            status="new",
            urgency="medium",
            created_at=timezone.now() - timedelta(hours=10),
        )
        out = StringIO()
        with caplog.at_level(logging.INFO, logger="tickets.management.commands.check_sla"):
            call_command("check_sla", stdout=out)

        assert "1 at risk" in out.getvalue()
        assert any("SLA AT RISK" in r.message for r in caplog.records)

    def test_resolved_tickets_excluded(self, _make_ticket):
        """Resolved tickets should not appear in the check."""
        _make_ticket(
            status="resolved",
            urgency="critical",
            created_at=timezone.now() - timedelta(hours=100),
            resolved_at=timezone.now() - timedelta(hours=1),
        )
        out = StringIO()
        call_command("check_sla", stdout=out)
        assert "0 ticket(s) checked" in out.getvalue()

    def test_mixed_tickets_correct_counts(self, _make_ticket, caplog):
        """Multiple tickets with different SLA states produce correct counts."""
        # Breached: critical, 3h old (1h limit)
        _make_ticket(
            status="new",
            urgency="critical",
            created_at=timezone.now() - timedelta(hours=3),
        )
        # At risk: medium, 10h old (12h limit, 80% = 9.6h)
        _make_ticket(
            status="new",
            urgency="medium",
            created_at=timezone.now() - timedelta(hours=10),
        )
        # On track: low, 1h old (24h limit)
        _make_ticket(
            status="new",
            urgency="low",
            created_at=timezone.now() - timedelta(hours=1),
        )

        out = StringIO()
        with caplog.at_level(logging.INFO, logger="tickets.management.commands.check_sla"):
            call_command("check_sla", stdout=out)

        output = out.getvalue()
        assert "3 ticket(s) checked" in output
        assert "1 breached" in output
        assert "1 at risk" in output
        assert "1 on track" in output
