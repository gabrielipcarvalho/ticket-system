"""Integration tests for `get_open_ticket_age_distribution` repo function."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.constants.roles import Role
from accounts.models import User
from tickets.models import Ticket
from tickets.repos import reporting_repo, tickets_repo
from tickets.types.dto import TicketDraft


def _create_ticket_at_age(user, *, days_ago: float, status: str = "new", org=None):
    """Helper: create a ticket then back-date its created_at by `days_ago` days."""
    org_id = org.id if org else user.organization_id
    draft = TicketDraft(
        title="Age dist test",
        description="x" * 50,
        pathway="issue",
        service_line="",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=org_id,
        opened_on_behalf=False,
    )
    ticket = tickets_repo.create_ticket(draft, actor_id=user.id)
    backdated = timezone.now() - timedelta(days=days_ago)
    Ticket.objects.filter(id=ticket.id).update(
        created_at=backdated, status=status,
    )
    return ticket


@pytest.mark.django_db
class TestGetOpenTicketAgeDistribution:
    def test_resolved_tickets_excluded(self, staff_user):
        _create_ticket_at_age(staff_user, days_ago=2.0, status="new")
        _create_ticket_at_age(staff_user, days_ago=2.0, status="resolved")
        now = timezone.now()
        counts = reporting_repo.get_open_ticket_age_distribution(now=now)
        # Only the open ticket counts; resolved is excluded.
        assert sum(counts.values()) == 1
        assert counts["1_3d"] == 1

    def test_organization_filter_applied(self, staff_user, org, second_org):
        _create_ticket_at_age(staff_user, days_ago=0.5, status="new", org=org)
        # Create a second user in second_org so we can attribute a ticket to it
        other_user = User.objects.create_user(
            email="other@example.com", password="x",
            first_name="O", last_name="ther", role=Role.STAFF.value,
            organization=second_org, is_active=True,
        )
        _create_ticket_at_age(other_user, days_ago=0.5, status="new", org=second_org)
        now = timezone.now()
        # Filter to first org only
        counts = reporting_repo.get_open_ticket_age_distribution(
            organization_id=org.id, now=now,
        )
        assert counts["0_1d"] == 1
        assert sum(counts.values()) == 1

    def test_all_buckets_populated(self, staff_user):
        # One ticket per bucket: < 1 day, 2 days, 5 days, 10 days, 20 days, 60 days
        ages = [0.5, 2.0, 5.0, 10.0, 20.0, 60.0]
        for d in ages:
            _create_ticket_at_age(staff_user, days_ago=d)
        now = timezone.now()
        counts = reporting_repo.get_open_ticket_age_distribution(now=now)
        assert counts["0_1d"] == 1
        assert counts["1_3d"] == 1
        assert counts["3_7d"] == 1
        assert counts["7_14d"] == 1
        assert counts["14_30d"] == 1
        assert counts["30d_plus"] == 1

    def test_age_boundary_edge_cases(self, staff_user):
        # Exactly 1 day → 1_3d (>=1, <3)
        _create_ticket_at_age(staff_user, days_ago=1.0, status="new")
        # Exactly 30 days → 30d_plus (>=30)
        _create_ticket_at_age(staff_user, days_ago=30.0, status="new")
        now = timezone.now()
        counts = reporting_repo.get_open_ticket_age_distribution(now=now)
        assert counts["1_3d"] == 1
        assert counts["30d_plus"] == 1
        assert counts["0_1d"] == 0
        assert counts["14_30d"] == 0
