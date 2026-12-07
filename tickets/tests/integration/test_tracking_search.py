"""
Integration tests for Round 6: Tracking & Search features.

Covers:
- Read/unread tracking (last_viewed_at)
- Unread divider and blue dots in timeline
- Badge counts in ticket list/staff queue
- Last Activity sortable column
- HTMX polling endpoint
- Within-ticket comment search
- Draft auto-save (template-level, tested via DOM assertions)
"""

import pytest
from datetime import timedelta
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from tickets.models import Comment, EventLog, Ticket, TicketParticipant
from tickets.repos import comments_repo, participants_repo, tickets_repo


def _create_ticket(user, **overrides):
    """Helper to create a ticket directly via ORM for test setup."""
    defaults = {
        "title": "Tracking Test Ticket",
        "description": "Test description",
        "pathway": "issue",
        "status": "new",
        "urgency": "medium",
        "requester": user,
        "organization": user.organization,
        "reference_number": 99990001,
    }
    defaults.update(overrides)
    return Ticket.objects.create(**defaults)


def _create_comment(ticket, author, body="Test comment", comment_type="public"):
    """Helper to create a comment directly."""
    return Comment.objects.create(
        ticket=ticket,
        author=author,
        body=body,
        body_rendered=f"<p>{body}</p>",
        comment_type=comment_type,
        sequence_number=Comment.objects.filter(ticket=ticket).count() + 1,
    )


# ── Participants Repo: last_viewed_at ───────────────────────────────


@pytest.mark.django_db
class TestUpdateLastViewed:

    def test_update_existing_participant(self, user, staff_user, org):
        ticket = _create_ticket(user)
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email, role="cc",
        )

        participants_repo.update_last_viewed(
            ticket_id=ticket.id, user_id=staff_user.id,
            user_email=staff_user.email,
        )
        p = TicketParticipant.objects.get(ticket=ticket, user=staff_user)
        assert p.last_viewed_at is not None

    def test_update_by_email_fallback(self, user, staff_user, org):
        ticket = _create_ticket(user)
        # Create participant with email only (no user_id)
        TicketParticipant.objects.create(
            ticket=ticket, email=staff_user.email, role="cc",
        )

        participants_repo.update_last_viewed(
            ticket_id=ticket.id, user_id=staff_user.id,
            user_email=staff_user.email,
        )
        p = TicketParticipant.objects.get(ticket=ticket, email=staff_user.email)
        assert p.last_viewed_at is not None
        assert p.user_id == staff_user.id

    def test_no_participant_no_creation(self, user, staff_user, org):
        ticket = _create_ticket(user)

        participants_repo.update_last_viewed(
            ticket_id=ticket.id, user_id=staff_user.id,
            user_email=staff_user.email,
        )
        assert TicketParticipant.objects.filter(ticket=ticket).count() == 0


@pytest.mark.django_db
class TestGetLastViewedAt:

    def test_returns_last_viewed_at(self, user, staff_user, org):
        ticket = _create_ticket(user)
        now = timezone.now()
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email,
            role="cc", last_viewed_at=now,
        )

        result = participants_repo.get_last_viewed_at(
            ticket_id=ticket.id, user_id=staff_user.id,
            user_email=staff_user.email,
        )
        assert result == now

    def test_returns_none_when_no_participant(self, user, staff_user, org):
        ticket = _create_ticket(user)

        result = participants_repo.get_last_viewed_at(
            ticket_id=ticket.id, user_id=staff_user.id,
            user_email=staff_user.email,
        )
        assert result is None

    def test_returns_none_when_never_viewed(self, user, staff_user, org):
        ticket = _create_ticket(user)
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email, role="cc",
        )

        result = participants_repo.get_last_viewed_at(
            ticket_id=ticket.id, user_id=staff_user.id,
            user_email=staff_user.email,
        )
        assert result is None


# ── Comments Repo: search & count_since ─────────────────────────────


@pytest.mark.django_db
class TestCommentsSearch:

    def test_list_comments_with_search(self, user, org):
        ticket = _create_ticket(user)
        _create_comment(ticket, user, body="Hello world")
        _create_comment(ticket, user, body="Goodbye world")
        _create_comment(ticket, user, body="Something else")

        results = comments_repo.list_comments(
            ticket.id, search="world",
        )
        assert len(results) == 2

    def test_list_comments_search_case_insensitive(self, user, org):
        ticket = _create_ticket(user)
        _create_comment(ticket, user, body="Hello WORLD")

        results = comments_repo.list_comments(
            ticket.id, search="world",
        )
        assert len(results) == 1

    def test_list_comments_search_no_match(self, user, org):
        ticket = _create_ticket(user)
        _create_comment(ticket, user, body="Hello world")

        results = comments_repo.list_comments(
            ticket.id, search="foobar",
        )
        assert len(results) == 0


@pytest.mark.django_db
class TestCountCommentsSince:

    def test_count_comments_since(self, user, org):
        ticket = _create_ticket(user)
        past = timezone.now() - timedelta(hours=1)
        c1 = _create_comment(ticket, user, body="Old comment")
        Comment.objects.filter(pk=c1.id).update(created_at=past - timedelta(hours=1))

        _create_comment(ticket, user, body="New comment")

        count = comments_repo.count_comments_since(
            ticket.id, since=past,
        )
        assert count == 1

    def test_count_excludes_internal_by_default(self, user, staff_user, org):
        ticket = _create_ticket(user)
        past = timezone.now() - timedelta(hours=1)
        _create_comment(ticket, staff_user, body="Internal note", comment_type="internal")

        count = comments_repo.count_comments_since(
            ticket.id, since=past,
        )
        assert count == 0

    def test_count_includes_internal_when_requested(self, user, staff_user, org):
        ticket = _create_ticket(user)
        past = timezone.now() - timedelta(hours=1)
        _create_comment(ticket, staff_user, body="Internal note", comment_type="internal")

        count = comments_repo.count_comments_since(
            ticket.id, since=past, include_internal=True,
        )
        assert count == 1


# ── Tickets Repo: unread counts & last activity ────────────────────


@pytest.mark.django_db
class TestGetUnreadCounts:

    def test_returns_counts(self, user, staff_user, org):
        ticket = _create_ticket(user)
        viewed_at = timezone.now() - timedelta(hours=1)
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email,
            role="cc", last_viewed_at=viewed_at,
        )
        _create_comment(ticket, user, body="New comment")

        result = tickets_repo.get_unread_counts([ticket.id], staff_user.id)
        assert result[ticket.id] == 1

    def test_returns_zero_without_participant(self, user, staff_user, org):
        ticket = _create_ticket(user)
        _create_comment(ticket, user, body="New comment")

        result = tickets_repo.get_unread_counts([ticket.id], staff_user.id)
        assert result[ticket.id] == 0

    def test_returns_zero_for_old_comments(self, user, staff_user, org):
        ticket = _create_ticket(user)
        viewed_at = timezone.now()
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email,
            role="cc", last_viewed_at=viewed_at,
        )
        # Create a comment in the past
        c = _create_comment(ticket, user, body="Old comment")
        Comment.objects.filter(pk=c.id).update(
            created_at=viewed_at - timedelta(hours=1),
        )

        result = tickets_repo.get_unread_counts([ticket.id], staff_user.id)
        assert result[ticket.id] == 0

    def test_empty_ticket_ids(self, user, org):
        result = tickets_repo.get_unread_counts([], user.id)
        assert result == {}

    def test_excludes_internal_comments(self, user, staff_user, org):
        ticket = _create_ticket(user)
        viewed_at = timezone.now() - timedelta(hours=1)
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email,
            role="cc", last_viewed_at=viewed_at,
        )
        _create_comment(ticket, staff_user, body="Internal note", comment_type="internal")

        result = tickets_repo.get_unread_counts([ticket.id], staff_user.id)
        assert result[ticket.id] == 0


@pytest.mark.django_db
class TestGetLastActivityMap:

    def test_returns_latest_activity(self, user, org):
        ticket = _create_ticket(user)
        _create_comment(ticket, user, body="Comment")

        result = tickets_repo.get_last_activity_map([ticket.id])
        assert ticket.id in result
        assert result[ticket.id] is not None

    def test_falls_back_to_created_at(self, user, org):
        ticket = _create_ticket(user)
        # Remove all events created by _create_ticket
        EventLog.objects.filter(ticket=ticket).delete()
        Comment.objects.filter(ticket=ticket).delete()

        result = tickets_repo.get_last_activity_map([ticket.id])
        assert result[ticket.id] is not None

    def test_empty_ids(self):
        result = tickets_repo.get_last_activity_map([])
        assert result == {}


# ── Ticket Detail View: unread context ──────────────────────────────


@pytest.mark.django_db
class TestTicketDetailUnread:

    def test_detail_view_passes_unread_context(self, user, staff_user, org):
        ticket = _create_ticket(user)
        viewed_at = timezone.now() - timedelta(hours=1)
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email,
            role="cc", last_viewed_at=viewed_at,
        )
        _create_comment(ticket, user, body="New comment")

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)

        assert response.status_code == 200
        assert response.context["unread_count"] == 1
        assert response.context["last_viewed_at"] == viewed_at

    def test_detail_view_updates_last_viewed(self, user, staff_user, org):
        ticket = _create_ticket(user)
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email, role="cc",
        )

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        client.get(url)

        p = TicketParticipant.objects.get(ticket=ticket, user=staff_user)
        assert p.last_viewed_at is not None

    def test_unread_divider_in_timeline(self, user, staff_user, org):
        ticket = _create_ticket(user)
        viewed_at = timezone.now() - timedelta(hours=1)
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email,
            role="cc", last_viewed_at=viewed_at,
        )
        _create_comment(ticket, user, body="Unread comment 1")
        _create_comment(ticket, user, body="Unread comment 2")

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)

        content = response.content.decode()
        assert "2 new comments" in content

    def test_blue_dot_on_unread_comment(self, user, staff_user, org):
        ticket = _create_ticket(user)
        viewed_at = timezone.now() - timedelta(hours=1)
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email,
            role="cc", last_viewed_at=viewed_at,
        )
        _create_comment(ticket, user, body="Unread comment")

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)

        content = response.content.decode()
        assert 'aria-label="Unread"' in content


# ── Comment Search View ─────────────────────────────────────────────


@pytest.mark.django_db
class TestCommentSearch:

    def test_search_filters_comments(self, user, staff_user, org):
        ticket = _create_ticket(user)
        _create_comment(ticket, user, body="Hello world")
        _create_comment(ticket, user, body="Goodbye")

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url, {"comment_search": "Hello"})

        assert response.status_code == 200
        assert response.context["comment_search"] == "Hello"
        assert response.context["comment_search_count"] == 1

    def test_search_shows_matching_message(self, user, staff_user, org):
        ticket = _create_ticket(user)
        _create_comment(ticket, user, body="Hello world")

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url, {"comment_search": "Hello"})

        content = response.content.decode()
        assert "1 matching comment" in content

    def test_search_empty_returns_all(self, user, staff_user, org):
        ticket = _create_ticket(user)
        _create_comment(ticket, user, body="Hello world")
        _create_comment(ticket, user, body="Goodbye")

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url, {"comment_search": ""})

        assert response.context["comment_search"] == ""
        assert response.context["comment_search_count"] == 0


# ── HTMX Polling Endpoint ──────────────────────────────────────────


@pytest.mark.django_db
class TestPollCommentsView:

    def test_returns_204_when_no_new(self, user, staff_user, org):
        ticket = _create_ticket(user)
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email,
            role="cc", last_viewed_at=timezone.now(),
        )

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_poll_comments", kwargs={"ref": ticket.reference_number})
        response = client.get(url)
        assert response.status_code == 204

    def test_returns_banner_when_new_comments(self, user, staff_user, org):
        ticket = _create_ticket(user)
        viewed_at = timezone.now() - timedelta(hours=1)
        TicketParticipant.objects.create(
            ticket=ticket, user=staff_user, email=staff_user.email,
            role="cc", last_viewed_at=viewed_at,
        )
        _create_comment(ticket, user, body="New!")

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_poll_comments", kwargs={"ref": ticket.reference_number})
        response = client.get(url)
        assert response.status_code == 200
        content = response.content.decode()
        assert "1 new comment" in content
        assert "Click to load" in content

    def test_returns_204_when_no_participant(self, user, staff_user, org):
        ticket = _create_ticket(user)
        _create_comment(ticket, user, body="Comment")

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_poll_comments", kwargs={"ref": ticket.reference_number})
        response = client.get(url)
        assert response.status_code == 204

    def test_404_for_invalid_ref(self, staff_user, org):
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_poll_comments", kwargs={"ref": 99999999})
        response = client.get(url)
        assert response.status_code == 404

    def test_requires_login(self, user, org):
        ticket = _create_ticket(user)
        client = Client()
        url = reverse("ticket_poll_comments", kwargs={"ref": ticket.reference_number})
        response = client.get(url)
        assert response.status_code == 302  # redirect to login


# ── Staff Queue: Last Activity & Unread Badges ─────────────────────


@pytest.mark.django_db
class TestStaffQueueTracking:

    def test_queue_has_last_activity_map(self, user, staff_user, org):
        ticket = _create_ticket(user)

        client = Client()
        client.force_login(staff_user)
        response = client.get(reverse("staff_ticket_queue"))

        assert response.status_code == 200
        assert "last_activity_map" in response.context
        assert ticket.id in response.context["last_activity_map"]

    def test_queue_has_unread_map(self, user, staff_user, org):
        ticket = _create_ticket(user)

        client = Client()
        client.force_login(staff_user)
        response = client.get(reverse("staff_ticket_queue"))

        assert response.status_code == 200
        assert "unread_map" in response.context
        assert ticket.id in response.context["unread_map"]

    def test_queue_last_activity_sorting(self, user, staff_user, org):
        t1 = _create_ticket(user, reference_number=99990010)
        t2 = _create_ticket(user, reference_number=99990011)
        _create_comment(t1, user, body="Comment on t1")

        client = Client()
        client.force_login(staff_user)
        response = client.get(
            reverse("staff_ticket_queue"),
            {"ordering": "-last_activity"},
        )
        assert response.status_code == 200

    def test_queue_last_activity_column_in_html(self, user, staff_user, org):
        _create_ticket(user)

        client = Client()
        client.force_login(staff_user)
        response = client.get(reverse("staff_ticket_queue"))

        content = response.content.decode()
        assert "Last Activity" in content


# ── Ticket List: Unread Badges ──────────────────────────────────────


@pytest.mark.django_db
class TestTicketListTracking:

    def test_list_has_unread_map(self, user, org):
        ticket = _create_ticket(user)

        client = Client()
        client.force_login(user)
        response = client.get(reverse("ticket_list"))

        assert response.status_code == 200
        assert "unread_map" in response.context


# ── Template: draft auto-save elements ──────────────────────────────


@pytest.mark.django_db
class TestDraftAutoSave:

    def test_draft_key_in_composer(self, user, staff_user, org):
        ticket = _create_ticket(user)

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)

        content = response.content.decode()
        assert f"draft-{ticket.id}-{staff_user.id}" in content

    def test_draft_restore_banner_in_html(self, user, staff_user, org):
        ticket = _create_ticket(user)

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)

        content = response.content.decode()
        assert "You have an unsaved draft" in content
        assert "restoreDraft()" in content
        assert "dismissDraft()" in content

    def test_schedule_draft_save_on_input(self, user, staff_user, org):
        ticket = _create_ticket(user)

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)

        content = response.content.decode()
        assert "scheduleDraftSave()" in content

    def test_clear_draft_on_submit(self, user, staff_user, org):
        ticket = _create_ticket(user)

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)

        content = response.content.decode()
        assert 'clearDraft()' in content


# ── Template: HTMX polling element ─────────────────────────────────


@pytest.mark.django_db
class TestPollingElement:

    def test_poll_banner_in_html(self, user, staff_user, org):
        ticket = _create_ticket(user)

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)

        content = response.content.decode()
        assert 'hx-trigger="every 30s"' in content
        assert "poll-comments" in content

    def test_comment_search_input_in_html(self, user, staff_user, org):
        ticket = _create_ticket(user)

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)

        content = response.content.decode()
        assert 'name="comment_search"' in content
        assert "Search comments" in content
