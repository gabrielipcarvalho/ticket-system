"""
Integration tests for comment views — DB-backed.

Tests comment posting, permissions, validation, timeline rendering,
internal notes, on-behalf posting, replies, and thread view.
"""

import uuid

import pytest
from django.test import Client
from django.urls import reverse

from tickets.models import Comment, Ticket, TicketParticipant


def _create_ticket(user, ref=99980001):
    """Helper to create a ticket for view tests."""
    return Ticket.objects.create(
        title="View Test Ticket",
        description="A ticket for comment view tests.",
        pathway="issue",
        requester=user,
        organization=user.organization,
        reference_number=ref,
    )


@pytest.mark.django_db
class TestCommentPostRequiresLogin:
    def test_redirects_when_not_logged_in(self):
        client = Client()
        url = reverse("ticket_comment", kwargs={"ref": 12345678})
        response = client.post(url, {"body": "test"})
        assert response.status_code == 302
        assert "/accounts/login/" in response.url


@pytest.mark.django_db
class TestCommentPostPermissions:
    def test_owner_can_post(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Owner comment"})
        assert response.status_code == 302
        assert Comment.objects.filter(ticket=ticket).count() == 1

    def test_staff_can_post(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Staff comment"})
        assert response.status_code == 302
        assert Comment.objects.filter(ticket=ticket).count() == 1

    def test_org_admin_can_post(self, user, org_admin_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(org_admin_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Org admin comment"})
        assert response.status_code == 302
        assert Comment.objects.filter(ticket=ticket).count() == 1

    def test_participant_can_post(self, user, second_org_user):
        ticket = _create_ticket(user)
        TicketParticipant.objects.create(
            ticket=ticket,
            user=second_org_user,
            email=second_org_user.email,
        )
        client = Client()
        client.force_login(second_org_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Participant comment"})
        assert response.status_code == 302
        assert Comment.objects.filter(ticket=ticket).count() == 1

    def test_non_participant_gets_404(self, user, second_org_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(second_org_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Unauthorized comment"})
        assert response.status_code == 404


@pytest.mark.django_db
class TestCommentPostNonexistentTicket:
    def test_nonexistent_ticket_returns_404(self, user):
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": 99999999})
        response = client.post(url, {"body": "test"})
        assert response.status_code == 404


@pytest.mark.django_db
class TestCommentPostValidation:
    def test_empty_body_rejected(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": ""})
        assert response.status_code == 302  # redirects back
        assert Comment.objects.filter(ticket=ticket).count() == 0

    def test_whitespace_only_body_rejected(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "   \n  "})
        assert response.status_code == 302
        assert Comment.objects.filter(ticket=ticket).count() == 0

    def test_over_50k_chars_rejected(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        long_body = "x" * 50_001
        response = client.post(url, {"body": long_body})
        assert response.status_code == 302
        assert Comment.objects.filter(ticket=ticket).count() == 0


@pytest.mark.django_db
class TestCommentPostSuccess:
    def test_valid_comment_redirects(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Great comment"})
        assert response.status_code == 302
        expected_url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        assert expected_url in response.url

    def test_creates_in_db(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        client.post(url, {"body": "Persisted comment"})
        comment = Comment.objects.get(ticket=ticket)
        assert comment.body == "Persisted comment"
        assert comment.author == user
        assert comment.comment_type == "public"

    def test_renders_markdown(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        client.post(url, {"body": "**bold text**"})
        comment = Comment.objects.get(ticket=ticket)
        assert "<strong>bold text</strong>" in comment.body_rendered

    def test_logs_event(self, user):
        from tickets.models import EventLog
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        client.post(url, {"body": "Event logged"})
        assert EventLog.objects.filter(
            ticket=ticket,
            action="comment_added",
        ).exists()

    def test_success_message(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Success msg"}, follow=True)
        messages_list = list(response.context["messages"])
        assert any("Comment added" in str(m) for m in messages_list)


@pytest.mark.django_db
class TestDetailShowsTimeline:
    def test_detail_shows_comments_in_timeline(self, user):
        ticket = _create_ticket(user)
        Comment.objects.create(
            ticket=ticket,
            author=user,
            body="Visible comment",
            body_rendered="<p>Visible comment</p>",
            comment_type="public",
            sequence_number=1,
        )
        client = Client()
        client.force_login(user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)
        assert response.status_code == 200
        assert "Visible comment" in response.content.decode()

    def test_detail_interleaves_events_and_comments(self, user):
        from tickets.models import EventLog
        ticket = _create_ticket(user)
        EventLog.objects.create(
            ticket=ticket,
            actor=user,
            action="created",
            new_value="new",
        )
        Comment.objects.create(
            ticket=ticket,
            author=user,
            body="A timeline comment",
            body_rendered="<p>A timeline comment</p>",
            comment_type="public",
            sequence_number=1,
        )
        client = Client()
        client.force_login(user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)
        content = response.content.decode()
        assert "Created" in content
        assert "A timeline comment" in content
        # Timeline items should be in the context
        assert "timeline_items" in response.context


@pytest.mark.django_db
class TestInternalNotePosting:
    def test_staff_can_post_internal(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Internal note", "comment_type": "internal"})
        assert response.status_code == 302
        comment = Comment.objects.get(ticket=ticket)
        assert comment.comment_type == "internal"

    def test_client_cannot_post_internal(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Internal note", "comment_type": "internal"})
        assert response.status_code == 403
        assert Comment.objects.filter(ticket=ticket).count() == 0

    def test_internal_hidden_from_client_timeline(self, user, staff_user):
        ticket = _create_ticket(user)
        Comment.objects.create(
            ticket=ticket,
            author=staff_user,
            body="Secret internal note",
            body_rendered="<p>Secret internal note</p>",
            comment_type="internal",
            sequence_number=0,
            internal_sequence_number=1,
        )
        client = Client()
        client.force_login(user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)
        content = response.content.decode()
        assert "Secret internal note" not in content

    def test_internal_visible_to_staff_timeline(self, user, staff_user):
        ticket = _create_ticket(user)
        Comment.objects.create(
            ticket=ticket,
            author=staff_user,
            body="Staff-visible internal note",
            body_rendered="<p>Staff-visible internal note</p>",
            comment_type="internal",
            sequence_number=0,
            internal_sequence_number=1,
        )
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)
        content = response.content.decode()
        assert "Staff-visible internal note" in content


@pytest.mark.django_db
class TestOnBehalfPosting:
    def test_staff_can_post_on_behalf(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "On behalf msg", "comment_type": "on_behalf"})
        assert response.status_code == 302
        comment = Comment.objects.get(ticket=ticket)
        assert comment.comment_type == "on_behalf"

    def test_client_cannot_post_on_behalf(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "On behalf msg", "comment_type": "on_behalf"})
        assert response.status_code == 403
        assert Comment.objects.filter(ticket=ticket).count() == 0

    def test_on_behalf_shows_org_name(self, user, staff_user):
        ticket = _create_ticket(user)
        Comment.objects.create(
            ticket=ticket,
            author=staff_user,
            body="On behalf content",
            body_rendered="<p>On behalf content</p>",
            comment_type="on_behalf",
            sequence_number=1,
        )
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)
        content = response.content.decode()
        assert "On behalf content" in content
        assert "On Behalf" in content


@pytest.mark.django_db
class TestReplyPosting:
    def test_valid_parent_id_creates_reply(self, user):
        ticket = _create_ticket(user)
        parent = Comment.objects.create(
            ticket=ticket,
            author=user,
            body="Parent comment",
            body_rendered="<p>Parent comment</p>",
            comment_type="public",
            sequence_number=1,
        )
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Reply", "parent_id": str(parent.id)})
        assert response.status_code == 302
        reply = Comment.objects.filter(ticket=ticket).exclude(pk=parent.id).get()
        assert reply.parent_id == parent.id

    def test_invalid_parent_id_creates_top_level(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {
            "body": "Reply to nothing",
            "parent_id": str(uuid.uuid4()),
        })
        assert response.status_code == 302
        comment = Comment.objects.get(ticket=ticket)
        assert comment.parent_id is None

    def test_reply_shows_quoted_header(self, user):
        ticket = _create_ticket(user)
        parent = Comment.objects.create(
            ticket=ticket,
            author=user,
            body="Original message with details",
            body_rendered="<p>Original message with details</p>",
            comment_type="public",
            sequence_number=1,
        )
        Comment.objects.create(
            ticket=ticket,
            author=user,
            body="My reply",
            body_rendered="<p>My reply</p>",
            comment_type="public",
            sequence_number=2,
            parent=parent,
        )
        client = Client()
        client.force_login(user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = client.get(url)
        content = response.content.decode()
        assert "Replying to" in content
        assert "Original message with details" in content


@pytest.mark.django_db
class TestInvalidCommentType:
    def test_resolution_type_rejected(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Resolution", "comment_type": "resolution"})
        assert response.status_code == 400
        assert Comment.objects.filter(ticket=ticket).count() == 0

    def test_unknown_type_rejected(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"body": "Bad type", "comment_type": "faketype"})
        assert response.status_code == 400
        assert Comment.objects.filter(ticket=ticket).count() == 0


@pytest.mark.django_db
class TestThreadView:
    def test_thread_view_returns_200(self, user):
        ticket = _create_ticket(user)
        root = Comment.objects.create(
            ticket=ticket,
            author=user,
            body="Thread root",
            body_rendered="<p>Thread root</p>",
            comment_type="public",
            sequence_number=1,
        )
        client = Client()
        client.force_login(user)
        url = reverse("ticket_thread", kwargs={
            "ref": ticket.reference_number,
            "comment_id": root.id,
        })
        response = client.get(url)
        assert response.status_code == 200
        assert "Thread root" in response.content.decode()

    def test_thread_view_shows_only_thread(self, user):
        ticket = _create_ticket(user)
        root = Comment.objects.create(
            ticket=ticket,
            author=user,
            body="Thread root",
            body_rendered="<p>Thread root</p>",
            comment_type="public",
            sequence_number=1,
        )
        Comment.objects.create(
            ticket=ticket,
            author=user,
            body="Thread reply",
            body_rendered="<p>Thread reply</p>",
            comment_type="public",
            sequence_number=2,
            parent=root,
        )
        Comment.objects.create(
            ticket=ticket,
            author=user,
            body="Unrelated comment",
            body_rendered="<p>Unrelated comment</p>",
            comment_type="public",
            sequence_number=3,
        )
        client = Client()
        client.force_login(user)
        url = reverse("ticket_thread", kwargs={
            "ref": ticket.reference_number,
            "comment_id": root.id,
        })
        response = client.get(url)
        content = response.content.decode()
        assert "Thread root" in content
        assert "Thread reply" in content
        assert "Unrelated comment" not in content

    def test_thread_view_shows_back_link(self, user):
        ticket = _create_ticket(user)
        root = Comment.objects.create(
            ticket=ticket,
            author=user,
            body="Root",
            body_rendered="<p>Root</p>",
            comment_type="public",
            sequence_number=1,
        )
        client = Client()
        client.force_login(user)
        url = reverse("ticket_thread", kwargs={
            "ref": ticket.reference_number,
            "comment_id": root.id,
        })
        response = client.get(url)
        content = response.content.decode()
        assert "Back to full timeline" in content

    def test_thread_view_404_for_wrong_ticket(self, user):
        ticket1 = _create_ticket(user, ref=99980002)
        ticket2 = _create_ticket(user, ref=99980003)
        root = Comment.objects.create(
            ticket=ticket1,
            author=user,
            body="On ticket1",
            body_rendered="<p>On ticket1</p>",
            comment_type="public",
            sequence_number=1,
        )
        client = Client()
        client.force_login(user)
        url = reverse("ticket_thread", kwargs={
            "ref": ticket2.reference_number,
            "comment_id": root.id,
        })
        response = client.get(url)
        assert response.status_code == 404

    def test_thread_view_access_control(self, user, second_org_user):
        ticket = _create_ticket(user)
        root = Comment.objects.create(
            ticket=ticket,
            author=user,
            body="Root",
            body_rendered="<p>Root</p>",
            comment_type="public",
            sequence_number=1,
        )
        client = Client()
        client.force_login(second_org_user)
        url = reverse("ticket_thread", kwargs={
            "ref": ticket.reference_number,
            "comment_id": root.id,
        })
        response = client.get(url)
        assert response.status_code == 404

    def test_thread_view_internal_hidden_from_client(self, user, staff_user):
        ticket = _create_ticket(user)
        root = Comment.objects.create(
            ticket=ticket,
            author=staff_user,
            body="Internal thread root",
            body_rendered="<p>Internal thread root</p>",
            comment_type="internal",
            sequence_number=0,
            internal_sequence_number=1,
        )
        client = Client()
        client.force_login(user)
        url = reverse("ticket_thread", kwargs={
            "ref": ticket.reference_number,
            "comment_id": root.id,
        })
        response = client.get(url)
        assert response.status_code == 404

    def test_thread_view_requires_login(self):
        client = Client()
        url = reverse("ticket_thread", kwargs={
            "ref": 12345678,
            "comment_id": uuid.uuid4(),
        })
        response = client.get(url)
        assert response.status_code == 302
        assert "/accounts/login/" in response.url

    def test_thread_view_is_thread_view_context(self, user):
        ticket = _create_ticket(user)
        root = Comment.objects.create(
            ticket=ticket,
            author=user,
            body="Root",
            body_rendered="<p>Root</p>",
            comment_type="public",
            sequence_number=1,
        )
        client = Client()
        client.force_login(user)
        url = reverse("ticket_thread", kwargs={
            "ref": ticket.reference_number,
            "comment_id": root.id,
        })
        response = client.get(url)
        assert response.context["is_thread_view"] is True


@pytest.mark.django_db
class TestParticipantAddView:
    def test_add_cc_creates_participant(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_participant_add", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"email": "newcc@example.com"})
        assert response.status_code == 302
        assert TicketParticipant.objects.filter(
            ticket=ticket, email="newcc@example.com",
        ).exists()

    def test_duplicate_email_rejected(self, user, staff_user):
        ticket = _create_ticket(user)
        TicketParticipant.objects.create(
            ticket=ticket, email="existing@example.com",
        )
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_participant_add", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"email": "existing@example.com"}, follow=True)
        assert response.status_code == 200
        assert TicketParticipant.objects.filter(
            ticket=ticket, email="existing@example.com",
        ).count() == 1

    def test_invalid_email_rejected(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_participant_add", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"email": "notanemail"}, follow=True)
        assert response.status_code == 200
        assert TicketParticipant.objects.filter(ticket=ticket).count() == 0

    def test_empty_email_rejected(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_participant_add", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"email": ""}, follow=True)
        assert response.status_code == 200
        assert TicketParticipant.objects.filter(ticket=ticket).count() == 0

    def test_owner_can_add_cc(self, user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(user)
        url = reverse("ticket_participant_add", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"email": "newcc@example.com"})
        assert response.status_code == 302
        assert TicketParticipant.objects.filter(
            ticket=ticket, email="newcc@example.com",
        ).exists()

    def test_unauthenticated_redirects(self):
        client = Client()
        url = reverse("ticket_participant_add", kwargs={"ref": 99980001})
        response = client.post(url, {"email": "test@example.com"})
        assert response.status_code == 302
        assert "/accounts/login/" in response.url


@pytest.mark.django_db
class TestParticipantRemoveView:
    def test_staff_cannot_remove_others_participant(self, user, staff_user):
        """Non-admin staff cannot remove other participants (only portal admins can)."""
        ticket = _create_ticket(user)
        p = TicketParticipant.objects.create(
            ticket=ticket, email="toremove@example.com",
        )
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_participant_remove", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"participant_id": str(p.id)})
        assert response.status_code == 403
        assert TicketParticipant.objects.filter(pk=p.id).exists()

    def test_client_can_leave_self(self, user, second_org_user):
        ticket = _create_ticket(user)
        p = TicketParticipant.objects.create(
            ticket=ticket,
            user=second_org_user,
            email=second_org_user.email,
        )
        client = Client()
        client.force_login(second_org_user)
        url = reverse("ticket_participant_remove", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"participant_id": str(p.id)})
        assert response.status_code == 302
        assert not TicketParticipant.objects.filter(pk=p.id).exists()

    def test_client_cannot_remove_others(self, user, second_org_user, staff_user):
        ticket = _create_ticket(user)
        TicketParticipant.objects.create(
            ticket=ticket,
            user=second_org_user,
            email=second_org_user.email,
        )
        p_staff = TicketParticipant.objects.create(
            ticket=ticket,
            user=staff_user,
            email=staff_user.email,
        )
        client = Client()
        client.force_login(second_org_user)
        url = reverse("ticket_participant_remove", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"participant_id": str(p_staff.id)})
        assert response.status_code == 403
        assert TicketParticipant.objects.filter(pk=p_staff.id).exists()

    def test_missing_participant_id_returns_400(self, user, staff_user):
        ticket = _create_ticket(user)
        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_participant_remove", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"participant_id": ""})
        assert response.status_code == 400


@pytest.mark.django_db
class TestSplitSubmitButton:
    """Tests for the 'Post & Resolve' split button."""

    def test_submit_and_resolve(self, user, staff_user):
        """Staff can post a comment and resolve the ticket in one action."""
        ticket = _create_ticket(user)
        # Move ticket to in_progress first (resolve requires in_progress)
        ticket.status = "in_progress"
        ticket.save(update_fields=["status"])

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {
            "body": "Resolved via split button",
            "status_transition": "resolve",
        })
        assert response.status_code == 302

        # Verify comment was created
        assert Comment.objects.filter(ticket=ticket, body="Resolved via split button").exists()

        # Verify ticket status changed
        ticket.refresh_from_db()
        assert ticket.status == "resolved"

    def test_submit_and_resolve_from_resolved(self, user, staff_user):
        """Staff can post a comment on a resolved ticket (status stays resolved)."""
        ticket = _create_ticket(user)
        # Ticket is already resolved
        ticket.status = "resolved"
        ticket.save(update_fields=["status"])

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {
            "body": "Comment on resolved ticket",
            "status_transition": "resolve",
        })
        assert response.status_code == 302

        # Verify comment was created
        assert Comment.objects.filter(ticket=ticket, body="Comment on resolved ticket").exists()

        # Verify ticket status unchanged (already resolved, resolve action invalid)
        ticket.refresh_from_db()
        assert ticket.status == "resolved"

    def test_submit_no_transition(self, user, staff_user):
        """Posting without status_transition does not change ticket status."""
        ticket = _create_ticket(user)
        original_status = ticket.status

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {
            "body": "Normal comment",
            "status_transition": "",
        })
        assert response.status_code == 302
        ticket.refresh_from_db()
        assert ticket.status == original_status

    def test_invalid_transition_still_posts_comment(self, user, staff_user):
        """If the transition is invalid, the comment is still posted but status unchanged."""
        ticket = _create_ticket(user)
        # Ticket is "new" — cannot resolve directly

        client = Client()
        client.force_login(staff_user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {
            "body": "Tried to resolve from new",
            "status_transition": "resolve",
        }, follow=True)
        assert response.status_code == 200

        # Comment still created
        assert Comment.objects.filter(ticket=ticket, body="Tried to resolve from new").exists()

        # Status unchanged
        ticket.refresh_from_db()
        assert ticket.status == "new"

    def test_client_cannot_use_split_button(self, user):
        """Non-staff users cannot trigger status transitions via split button."""
        ticket = _create_ticket(user)
        ticket.status = "in_progress"
        ticket.save(update_fields=["status"])

        client = Client()
        client.force_login(user)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {
            "body": "Client trying to resolve",
            "status_transition": "resolve",
        })
        assert response.status_code == 302

        # Comment posted
        assert Comment.objects.filter(ticket=ticket).exists()

        # Status NOT changed (client is not staff)
        ticket.refresh_from_db()
        assert ticket.status == "in_progress"
