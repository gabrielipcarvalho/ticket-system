"""
Integration tests for @mention functionality — DB-backed.

Tests mention search API, auto-CC, auto-BCC, BCC promotion, dedup.
"""

import uuid

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import User
from tickets.models import Comment, Ticket, TicketParticipant


def _create_ticket(user, ref=99970001):
    """Helper to create a ticket for mention tests."""
    return Ticket.objects.create(
        title="Mention Test Ticket",
        description="A ticket for mention tests.",
        pathway="issue",
        requester=user,
        organization=user.organization,
        reference_number=ref,
    )


@pytest.mark.django_db
class TestMentionSearchView:
    def test_returns_json_array(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_mentions", kwargs={"ref": ticket.reference_number})
        response = client.get(url, {"q": "Alice"})
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_returns_matching_users(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_mentions", kwargs={"ref": ticket.reference_number})
        response = client.get(url, {"q": "Alice"})
        data = response.json()
        names = [u["name"] for u in data]
        assert any("Alice" in n for n in names)

    def test_excludes_self(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_mentions", kwargs={"ref": ticket.reference_number})
        response = client.get(url, {"q": "Tech"})
        data = response.json()
        ids = [u["id"] for u in data]
        assert str(staff_user.id) not in ids

    def test_empty_query_returns_empty(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_mentions", kwargs={"ref": ticket.reference_number})
        response = client.get(url, {"q": ""})
        data = response.json()
        assert data == []

    def test_unauthenticated_redirects(self):
        client = Client()
        url = reverse("ticket_mentions", kwargs={"ref": 99970001})
        response = client.get(url, {"q": "test"})
        assert response.status_code == 302

    def test_non_participant_gets_404(self, user, second_org_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(second_org_user)
        url = reverse("ticket_mentions", kwargs={"ref": ticket.reference_number})
        response = client.get(url, {"q": "Alice"})
        assert response.status_code == 404


@pytest.mark.django_db
class TestAutoCC:
    def test_mention_auto_adds_cc(self, user, staff_user, second_staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        body = f"@[Senior Tech]({second_staff_user.id}) please review this"
        client.post(url, {"body": body, "comment_type": "public"})
        assert TicketParticipant.objects.filter(
            ticket=ticket,
            user=second_staff_user,
            is_bcc=False,
        ).exists()

    def test_mention_in_internal_auto_adds_bcc(self, user, staff_user, second_staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        body = f"@[Senior Tech]({second_staff_user.id}) internal FYI"
        client.post(url, {"body": body, "comment_type": "internal"})
        assert TicketParticipant.objects.filter(
            ticket=ticket,
            user=second_staff_user,
            is_bcc=True,
        ).exists()


@pytest.mark.django_db
class TestBCCPromotion:
    def test_bcc_promoted_on_public_comment(self, user, staff_user, second_staff_user):
        ticket = _create_ticket(user)
        # Add second_staff as BCC participant
        TicketParticipant.objects.create(
            ticket=ticket,
            user=second_staff_user,
            email=second_staff_user.email,
            is_bcc=True,
        )
        # second_staff posts a public comment
        client = Client()
        client.force_login(second_staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        client.post(url, {"body": "Public from BCC", "comment_type": "public"})
        # BCC should be promoted to CC
        p = TicketParticipant.objects.get(ticket=ticket, user=second_staff_user)
        assert p.is_bcc is False

    def test_bcc_not_promoted_on_internal_comment(self, user, staff_user, second_staff_user):
        ticket = _create_ticket(user)
        TicketParticipant.objects.create(
            ticket=ticket,
            user=second_staff_user,
            email=second_staff_user.email,
            is_bcc=True,
        )
        client = Client()
        client.force_login(second_staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        client.post(url, {"body": "Internal from BCC", "comment_type": "internal"})
        p = TicketParticipant.objects.get(ticket=ticket, user=second_staff_user)
        assert p.is_bcc is True


@pytest.mark.django_db
class TestMentionDedup:
    def test_existing_participant_not_duplicated(self, user, staff_user, second_staff_user):
        ticket = _create_ticket(user)
        TicketParticipant.objects.create(
            ticket=ticket,
            user=second_staff_user,
            email=second_staff_user.email,
        )
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        body = f"@[Senior Tech]({second_staff_user.id}) already here"
        client.post(url, {"body": body, "comment_type": "public"})
        count = TicketParticipant.objects.filter(
            ticket=ticket, user=second_staff_user,
        ).count()
        assert count == 1

    def test_self_mention_not_added_as_participant(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        body = f"Mentioning myself @[Tech Support]({staff_user.id})"
        client.post(url, {"body": body, "comment_type": "public"})
        assert not TicketParticipant.objects.filter(
            ticket=ticket, user=staff_user,
        ).exists()
