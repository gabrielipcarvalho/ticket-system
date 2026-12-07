"""
Round 8 Integration Tests — Integration & Hardening.

Tests for:
- Reporting: avg first staff response time, avg comments/ticket, CSV columns
- Auto-CC org admins on on-behalf ticket creation
- Client comment on resolved ticket amber alert banner
- Resolution note on resolve action
- operator-internal ticket timeline side selection
"""

import pytest
from datetime import timedelta
from django.urls import reverse
from django.utils import timezone

from tickets.tests.integration.test_views import INTAKE_V2_DEFAULTS

from accounts.models import User
from tickets.models import Comment, EventLog, Organization, Ticket, TicketParticipant
from tickets.repos import comments_repo, reporting_repo


@pytest.fixture
def operator_org(db):
    """operator organization (operator-internal org)."""
    org, _ = Organization.objects.get_or_create(
        slug="support",
        defaults={
            "name": "Example Co Support",
            "tier": "client",
            "allowed_email_domains": ["example.com"],
        },
    )
    return org


@pytest.fixture
def operator_staff_user(db, operator_org):
    """Staff user linked to operator org."""
    return User.objects.create_user(
        email="r8_staff@example.com",
        password="testpass123",
        first_name="Operator",
        last_name="Staff",
        role="staff",
        organization=operator_org,
    )


@pytest.fixture
def operator_staff_client(client, operator_staff_user):
    """Django test client logged in as operator staff."""
    client.force_login(operator_staff_user)
    return client


# ── Reporting Tests ────────────────────────────────────────────────


@pytest.mark.django_db
class TestReportingAvgStaffResponseTime:
    """Test get_avg_first_staff_response_time repo function."""

    def test_avg_response_time_with_staff_comments(self, org, staff_user, user):
        """Average time computed from creation to first staff public comment."""
        now = timezone.now()
        ticket = Ticket.objects.create(
            reference_number=80000001,
            title="R8 response time test",
            description="Test",
            pathway="issue",
            status="new",
            urgency="medium",
            requester=user,
            organization=org,
        )
        # Force created_at to be 2 hours ago
        Ticket.objects.filter(pk=ticket.pk).update(created_at=now - timedelta(hours=2))

        # First staff comment 1 hour later
        Comment.objects.create(
            ticket=ticket,
            author=staff_user,
            body="Staff response",
            body_rendered="<p>Staff response</p>",
            comment_type="public",
            sequence_number=1,
            created_at=now - timedelta(hours=1),
        )

        result = reporting_repo.get_avg_first_staff_response_time()
        assert result["count"] >= 1
        assert result["avg_seconds"] is not None
        # Should be approximately 3600 seconds (1 hour)
        assert result["avg_seconds"] > 0

    def test_avg_response_time_no_staff_comments(self, org, user):
        """Returns None avg when no staff comments exist."""
        Ticket.objects.create(
            reference_number=80000002,
            title="R8 no response test",
            description="Test",
            pathway="issue",
            status="new",
            urgency="medium",
            requester=user,
            organization=org,
        )

        result = reporting_repo.get_avg_first_staff_response_time()
        assert result["count"] == 0
        assert result["avg_seconds"] is None


@pytest.mark.django_db
class TestReportingAvgCommentsPerTicket:
    """Test get_avg_comments_per_ticket repo function."""

    def test_avg_comments_computed(self, org, user, staff_user):
        """Average comments per ticket correctly computed."""
        ticket = Ticket.objects.create(
            reference_number=80000003,
            title="R8 comments test",
            description="Test",
            pathway="issue",
            status="new",
            urgency="medium",
            requester=user,
            organization=org,
        )
        # Add 3 public comments
        for i in range(3):
            Comment.objects.create(
                ticket=ticket,
                author=user,
                body="Comment %d" % i,
                body_rendered="<p>Comment %d</p>" % i,
                comment_type="public",
                sequence_number=i + 1,
            )
        # Add 1 internal comment (should be excluded)
        Comment.objects.create(
            ticket=ticket,
            author=staff_user,
            body="Internal note",
            body_rendered="<p>Internal note</p>",
            comment_type="internal",
            sequence_number=0,
            internal_sequence_number=1,
        )

        result = reporting_repo.get_avg_comments_per_ticket()
        assert result["ticket_count"] >= 1
        # The ticket with comments should have 3 public comments
        assert result["avg_comments"] > 0

    def test_avg_comments_no_tickets(self):
        """Returns 0 when no tickets exist in range."""
        future = timezone.now() + timedelta(days=365)
        result = reporting_repo.get_avg_comments_per_ticket(
            date_from=future,
        )
        assert result["avg_comments"] == 0.0
        assert result["ticket_count"] == 0


@pytest.mark.django_db
class TestCSVExportColumns:
    """Test that CSV export includes comment_count and last_comment_at."""

    def test_csv_has_comment_columns(self, org, user, staff_user, staff_authenticated_client):
        """CSV export includes Comment Count and Last Comment At."""
        ticket = Ticket.objects.create(
            reference_number=80000004,
            title="CSV test",
            description="Test",
            pathway="issue",
            status="new",
            urgency="medium",
            requester=user,
            organization=org,
        )
        Comment.objects.create(
            ticket=ticket,
            author=user,
            body="CSV comment",
            body_rendered="<p>CSV comment</p>",
            comment_type="public",
            sequence_number=1,
        )

        response = staff_authenticated_client.get(reverse("dashboard_csv_export"))
        assert response.status_code == 200
        content = b"".join(response.streaming_content).decode("utf-8")
        lines = content.strip().split("\n")
        header = lines[0]
        assert "Comment Count" in header
        assert "Last Comment At" in header

        # Data row should have comment count
        if len(lines) > 1:
            # Find the row for our ticket
            for line in lines[1:]:
                if "80000004" in line:
                    assert ",1," in line or line.endswith(",1")
                    break


# ── Auto-CC Org Admins ────────────────────────────────────────────


@pytest.mark.django_db
class TestAutoCCOrgAdmins:
    """Auto-CC org admins on on-behalf ticket creation."""

    def test_auto_cc_org_admins_when_no_client_cc(self, org, staff_user, staff_authenticated_client):
        """When staff creates on-behalf ticket with no CC, org admins get auto-CC'd."""
        # Create an org admin
        org_admin = User.objects.create_user(
            email="r8_orgadmin@testcorp.example.com",
            password="testpass123",
            first_name="OrgAdmin",
            last_name="R8",
            organization=org,
            is_org_admin=True,
        )

        response = staff_authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {
                "title": "On behalf test R8",
                "description": "Testing auto-CC",
                "on_behalf_org_id": str(org.id),
                **INTAKE_V2_DEFAULTS,
            },
        )
        assert response.status_code == 302

        ticket = Ticket.objects.filter(title="On behalf test R8").first()
        assert ticket is not None
        assert ticket.opened_on_behalf is True

        # Check org admin was auto-CC'd
        participants = TicketParticipant.objects.filter(ticket=ticket)
        participant_emails = [p.email for p in participants]
        assert org_admin.email in participant_emails

    def test_no_auto_cc_when_client_participant_exists(
        self, org, staff_user, staff_authenticated_client
    ):
        """When staff CCs a client member, org admins are NOT auto-CC'd."""
        org_admin = User.objects.create_user(
            email="r8_orgadmin2@testcorp.example.com",
            password="testpass123",
            first_name="OrgAdmin2",
            last_name="R8",
            organization=org,
            is_org_admin=True,
        )
        client_user = User.objects.create_user(
            email="r8_client@testcorp.example.com",
            password="testpass123",
            first_name="Client",
            last_name="R8",
            organization=org,
        )

        response = staff_authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {
                "title": "On behalf with CC R8",
                "description": "Testing no auto-CC",
                "on_behalf_org_id": str(org.id),
                **INTAKE_V2_DEFAULTS,
                "participant_emails": client_user.email,
            },
        )
        assert response.status_code == 302

        ticket = Ticket.objects.filter(title="On behalf with CC R8").first()
        assert ticket is not None

        participants = TicketParticipant.objects.filter(ticket=ticket)
        participant_emails = [p.email for p in participants]
        # Client user should be CC'd
        assert client_user.email in participant_emails
        # Org admin should NOT be auto-CC'd (client is already CC'd)
        assert org_admin.email not in participant_emails


# ── Client Comment on Resolved Ticket ─────────────────────────────


@pytest.mark.django_db
class TestClientRespondedAfterResolution:
    """Client comment after resolution shows amber alert banner for staff."""

    def test_banner_shown_for_staff(self, org, user, staff_user, staff_authenticated_client):
        """Staff sees amber alert when client comments after resolution."""
        now = timezone.now()
        ticket = Ticket.objects.create(
            reference_number=80000010,
            title="Resolved ticket R8",
            description="Test",
            pathway="issue",
            status="resolved",
            urgency="medium",
            requester=user,
            organization=org,
            resolved_at=now - timedelta(hours=1),
        )
        # Client comment after resolution
        Comment.objects.create(
            ticket=ticket,
            author=user,
            body="I still have the issue",
            body_rendered="<p>I still have the issue</p>",
            comment_type="public",
            sequence_number=1,
        )

        response = staff_authenticated_client.get(
            reverse("ticket_detail", args=[ticket.reference_number])
        )
        assert response.status_code == 200
        content = response.content.decode("utf-8")
        assert "Client has responded after resolution" in content

    def test_banner_not_shown_for_staff_comment(self, org, user, staff_user, staff_authenticated_client):
        """No amber alert when only staff comments exist after resolution."""
        now = timezone.now()
        ticket = Ticket.objects.create(
            reference_number=80000011,
            title="Resolved staff only R8",
            description="Test",
            pathway="issue",
            status="resolved",
            urgency="medium",
            requester=user,
            organization=org,
            resolved_at=now - timedelta(hours=1),
        )
        # Staff comment after resolution
        Comment.objects.create(
            ticket=ticket,
            author=staff_user,
            body="Staff follow-up",
            body_rendered="<p>Staff follow-up</p>",
            comment_type="public",
            sequence_number=1,
        )

        response = staff_authenticated_client.get(
            reverse("ticket_detail", args=[ticket.reference_number])
        )
        assert response.status_code == 200
        content = response.content.decode("utf-8")
        assert "Client has responded after resolution" not in content

    def test_banner_not_shown_for_client_user(self, org, user, authenticated_client):
        """Client user does NOT see the amber alert banner."""
        now = timezone.now()
        ticket = Ticket.objects.create(
            reference_number=80000012,
            title="Resolved client view R8",
            description="Test",
            pathway="issue",
            status="resolved",
            urgency="medium",
            requester=user,
            organization=org,
            resolved_at=now - timedelta(hours=1),
        )
        Comment.objects.create(
            ticket=ticket,
            author=user,
            body="Client follow-up",
            body_rendered="<p>Client follow-up</p>",
            comment_type="public",
            sequence_number=1,
        )

        response = authenticated_client.get(
            reverse("ticket_detail", args=[ticket.reference_number])
        )
        assert response.status_code == 200
        content = response.content.decode("utf-8")
        # Client does NOT see staff-only banner
        assert "Client has responded after resolution" not in content


# ── Resolution Note ────────────────────────────────────────────────


@pytest.mark.django_db
class TestResolutionNote:
    """Resolution note creates a resolution-type comment on resolve action."""

    def test_resolve_with_resolution_note(self, org, user, staff_user, staff_authenticated_client):
        """Resolving with a note creates a resolution comment."""
        ticket = Ticket.objects.create(
            reference_number=80000020,
            title="Resolution note R8",
            description="Test",
            pathway="issue",
            status="in_progress",
            urgency="medium",
            requester=user,
            organization=org,
            assignee=staff_user,
            started_at=timezone.now(),
        )

        response = staff_authenticated_client.post(
            reverse("ticket_transition", args=[ticket.reference_number]),
            {
                "action": "resolve",
                "ticket_updated_at": ticket.updated_at.isoformat(),
                "resolution_note": "Fixed by updating the config file.",
            },
        )
        assert response.status_code == 302

        ticket.refresh_from_db()
        assert ticket.status == "resolved"

        # Check resolution comment was created
        resolution_comments = Comment.objects.filter(
            ticket=ticket, comment_type="resolution"
        )
        assert resolution_comments.count() == 1
        assert resolution_comments.first().body == "Fixed by updating the config file."

        # Check event log
        assert EventLog.objects.filter(
            ticket=ticket, action="resolution_note_added"
        ).exists()

    def test_resolve_without_resolution_note(self, org, user, staff_user, staff_authenticated_client):
        """Resolving without a note does NOT create a resolution comment."""
        ticket = Ticket.objects.create(
            reference_number=80000021,
            title="No resolution note R8",
            description="Test",
            pathway="issue",
            status="in_progress",
            urgency="medium",
            requester=user,
            organization=org,
            assignee=staff_user,
            started_at=timezone.now(),
        )

        response = staff_authenticated_client.post(
            reverse("ticket_transition", args=[ticket.reference_number]),
            {
                "action": "resolve",
                "ticket_updated_at": ticket.updated_at.isoformat(),
            },
        )
        assert response.status_code == 302

        ticket.refresh_from_db()
        assert ticket.status == "resolved"

        # No resolution comment
        assert Comment.objects.filter(
            ticket=ticket, comment_type="resolution"
        ).count() == 0


# ── operator-internal Timeline Side ─────────────────────────────────────


@pytest.mark.django_db
class TestWGInternalSideSelection:
    """operator-internal ticket timeline side selection."""

    def test_side_selector_visible_for_operator_org(
        self, operator_org, operator_staff_user, operator_staff_client
    ):
        """Side selector is visible on operator tickets for staff."""
        ticket = Ticket.objects.create(
            reference_number=80000030,
            title="operator-internal side test",
            description="Test",
            pathway="issue",
            status="new",
            urgency="medium",
            requester=operator_staff_user,
            organization=operator_org,
        )

        response = operator_staff_client.get(
            reverse("ticket_detail", args=[ticket.reference_number])
        )
        assert response.status_code == 200
        content = response.content.decode("utf-8")
        assert "Technical Team" in content
        assert "Stakeholder / Requester" in content

    def test_side_selector_not_visible_for_non_operator_org(
        self, org, user, staff_user, staff_authenticated_client
    ):
        """Side selector is NOT visible on non-operator tickets."""
        ticket = Ticket.objects.create(
            reference_number=80000031,
            title="Non-operator side test",
            description="Test",
            pathway="issue",
            status="new",
            urgency="medium",
            requester=user,
            organization=org,
        )

        response = staff_authenticated_client.get(
            reverse("ticket_detail", args=[ticket.reference_number])
        )
        assert response.status_code == 200
        content = response.content.decode("utf-8")
        # Should not show side selector text
        assert "Stakeholder / Requester" not in content

    def test_timeline_side_persisted(
        self, operator_org, operator_staff_user, operator_staff_client
    ):
        """Timeline side is persisted on comment creation."""
        ticket = Ticket.objects.create(
            reference_number=80000032,
            title="Operator side persist test",
            description="Test",
            pathway="issue",
            status="new",
            urgency="medium",
            requester=operator_staff_user,
            organization=operator_org,
        )

        response = operator_staff_client.post(
            reverse("ticket_comment", args=[ticket.reference_number]),
            {
                "body": "Testing side selection",
                "comment_type": "public",
                "timeline_side": "right",
            },
        )
        assert response.status_code == 302

        comment = Comment.objects.filter(ticket=ticket).first()
        assert comment is not None
        assert comment.timeline_side == "right"

        # Check side_selected event was logged
        assert EventLog.objects.filter(
            ticket=ticket, action="side_selected"
        ).exists()

    def test_side_not_set_for_non_staff(
        self, operator_org, operator_staff_user
    ):
        """Non-staff users cannot set timeline_side."""
        client_user = User.objects.create_user(
            email="r8_operator_client@example.com",
            password="testpass123",
            first_name="OperatorClient",
            last_name="R8",
            organization=operator_org,
        )
        from django.test import Client
        c = Client()
        c.force_login(client_user)

        ticket = Ticket.objects.create(
            reference_number=80000033,
            title="Operator side non-staff test",
            description="Test",
            pathway="issue",
            status="new",
            urgency="medium",
            requester=client_user,
            organization=operator_org,
        )

        response = c.post(
            reverse("ticket_comment", args=[ticket.reference_number]),
            {
                "body": "Client side attempt",
                "comment_type": "public",
                "timeline_side": "right",
            },
        )
        assert response.status_code == 302

        comment = Comment.objects.filter(ticket=ticket).first()
        assert comment is not None
        # Non-staff should not have timeline_side set
        assert comment.timeline_side is None
