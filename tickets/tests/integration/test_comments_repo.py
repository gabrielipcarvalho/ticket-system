"""
Integration tests for comments_repo — DB-backed.

Tests sequence number assignment, CRUD operations, DTO mapping,
flat threading enforcement, list_thread, and parent preview fields.
"""

import uuid

import pytest

from tickets.models import Comment, CommentMention, Ticket
from tickets.repos import comments_repo
from tickets.repos.errors import NotFoundError
from tickets.types.repo_dto import CommentDetail


def _create_ticket(user):
    """Helper to create a ticket for comment tests."""
    return Ticket.objects.create(
        title="Test Ticket",
        description="A ticket for comment tests.",
        pathway="issue",
        requester=user,
        organization=user.organization,
        reference_number=99990001,
    )


@pytest.mark.django_db
class TestCreateComment:
    def test_first_public_comment_gets_sequence_1(self, user):
        ticket = _create_ticket(user)
        comment = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="First comment",
            body_rendered="<p>First comment</p>",
        )
        assert comment.sequence_number == 1

    def test_second_public_comment_gets_sequence_2(self, user):
        ticket = _create_ticket(user)
        comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="First",
            body_rendered="<p>First</p>",
        )
        second = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Second",
            body_rendered="<p>Second</p>",
        )
        assert second.sequence_number == 2

    def test_returns_comment_detail_dto(self, user):
        ticket = _create_ticket(user)
        comment = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Test body",
            body_rendered="<p>Test body</p>",
        )
        assert isinstance(comment, CommentDetail)
        assert comment.ticket_id == ticket.id
        assert comment.body == "Test body"

    def test_includes_author_info(self, user):
        ticket = _create_ticket(user)
        comment = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Author check",
            body_rendered="<p>Author check</p>",
        )
        assert comment.author_id == user.id
        assert comment.author_name == user.full_name
        assert comment.author_email == user.email

    def test_body_rendered_stored(self, user):
        ticket = _create_ticket(user)
        comment = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="**bold**",
            body_rendered="<p><strong>bold</strong></p>",
        )
        assert "<strong>bold</strong>" in comment.body_rendered

    def test_internal_note_gets_separate_sequence(self, user):
        ticket = _create_ticket(user)
        # Public comment #1
        comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Public",
            body_rendered="<p>Public</p>",
            comment_type="public",
        )
        # Internal note #1
        internal = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Internal",
            body_rendered="<p>Internal</p>",
            comment_type="internal",
        )
        assert internal.internal_sequence_number == 1
        assert internal.sequence_number == 0  # not a public sequence


@pytest.mark.django_db
class TestListComments:
    def test_list_chronological_order(self, user):
        ticket = _create_ticket(user)
        comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="First",
            body_rendered="<p>First</p>",
        )
        comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Second",
            body_rendered="<p>Second</p>",
        )
        result = comments_repo.list_comments(ticket.id)
        assert len(result) == 2
        assert result[0].body == "First"
        assert result[1].body == "Second"

    def test_excludes_internal_by_default(self, user):
        ticket = _create_ticket(user)
        comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Public",
            body_rendered="<p>Public</p>",
        )
        comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Internal",
            body_rendered="<p>Internal</p>",
            comment_type="internal",
        )
        result = comments_repo.list_comments(ticket.id)
        assert len(result) == 1
        assert result[0].body == "Public"

    def test_includes_internal_when_requested(self, user):
        ticket = _create_ticket(user)
        comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Public",
            body_rendered="<p>Public</p>",
        )
        comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Internal",
            body_rendered="<p>Internal</p>",
            comment_type="internal",
        )
        result = comments_repo.list_comments(ticket.id, include_internal=True)
        assert len(result) == 2

    def test_empty_list_for_no_comments(self, user):
        ticket = _create_ticket(user)
        result = comments_repo.list_comments(ticket.id)
        assert result == []


@pytest.mark.django_db
class TestGetComment:
    def test_get_by_id(self, user):
        ticket = _create_ticket(user)
        created = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Get me",
            body_rendered="<p>Get me</p>",
        )
        fetched = comments_repo.get_comment(created.id)
        assert fetched.id == created.id
        assert fetched.body == "Get me"

    def test_not_found_raises(self):
        with pytest.raises(NotFoundError):
            comments_repo.get_comment(uuid.uuid4())


@pytest.mark.django_db
class TestCreateCommentWithParent:
    def test_reply_sets_parent_id(self, user):
        ticket = _create_ticket(user)
        parent = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Parent",
            body_rendered="<p>Parent</p>",
        )
        reply = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply",
            body_rendered="<p>Reply</p>",
            parent_id=parent.id,
        )
        assert reply.parent_id == parent.id

    def test_reply_to_reply_preserves_direct_parent(self, user):
        ticket = _create_ticket(user)
        root = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Root",
            body_rendered="<p>Root</p>",
        )
        reply = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply to root",
            body_rendered="<p>Reply to root</p>",
            parent_id=root.id,
        )
        # Reply-to-reply preserves direct parent (no root normalization)
        reply_to_reply = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply to reply",
            body_rendered="<p>Reply to reply</p>",
            parent_id=reply.id,
        )
        assert reply_to_reply.parent_id == reply.id

    def test_invalid_parent_id_clears_to_none(self, user):
        ticket = _create_ticket(user)
        comment = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Orphan reply",
            body_rendered="<p>Orphan reply</p>",
            parent_id=uuid.uuid4(),  # nonexistent
        )
        assert comment.parent_id is None

    def test_parent_on_different_ticket_clears(self, user):
        ticket1 = _create_ticket(user)
        ticket2 = Ticket.objects.create(
            title="Other Ticket",
            description="Another ticket.",
            pathway="issue",
            requester=user,
            organization=user.organization,
            reference_number=99990002,
        )
        parent = comments_repo.create_comment(
            ticket_id=ticket1.id,
            author_id=user.id,
            body="On ticket1",
            body_rendered="<p>On ticket1</p>",
        )
        # Try to reply from ticket2
        reply = comments_repo.create_comment(
            ticket_id=ticket2.id,
            author_id=user.id,
            body="Reply from ticket2",
            body_rendered="<p>Reply from ticket2</p>",
            parent_id=parent.id,
        )
        assert reply.parent_id is None

    def test_reply_inherits_public_sequence(self, user):
        ticket = _create_ticket(user)
        comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Parent",
            body_rendered="<p>Parent</p>",
        )
        reply = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply",
            body_rendered="<p>Reply</p>",
            parent_id=None,
        )
        assert reply.sequence_number == 2

    def test_internal_reply_uses_internal_sequence(self, user):
        """Two internal notes get separate internal_sequence_numbers."""
        ticket = _create_ticket(user)
        internal1 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Internal 1",
            body_rendered="<p>Internal 1</p>",
            comment_type="internal",
        )
        internal2 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Internal 2",
            body_rendered="<p>Internal 2</p>",
            comment_type="internal",
        )
        assert internal2.internal_sequence_number == 2
        assert internal2.sequence_number == 0

    def test_internal_note_cannot_be_reply(self, user):
        """Internal note with parent_id has parent_id silently cleared."""
        ticket = _create_ticket(user)
        public = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Public",
            body_rendered="<p>Public</p>",
        )
        internal = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Internal trying to reply",
            body_rendered="<p>Internal trying to reply</p>",
            comment_type="internal",
            parent_id=public.id,
        )
        assert internal.parent_id is None

    def test_cannot_reply_to_internal_note(self, user):
        """Public comment replying to internal note has parent_id cleared."""
        ticket = _create_ticket(user)
        internal = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Internal",
            body_rendered="<p>Internal</p>",
            comment_type="internal",
        )
        public = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Trying to reply to internal",
            body_rendered="<p>Trying to reply to internal</p>",
            parent_id=internal.id,
        )
        assert public.parent_id is None


@pytest.mark.django_db
@pytest.mark.usefixtures("django_db_setup", "django_db_blocker")
class TestListThreadNested:
    """Tests for list_thread with nested replies (replies to replies)."""

    def test_returns_root_and_direct_replies(self, user):
        """list_thread returns root + direct children."""
        ticket = _create_ticket(user)
        root = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Root",
            body_rendered="<p>Root</p>",
        )
        reply1 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply 1",
            body_rendered="<p>Reply 1</p>",
            parent_id=root.id,
        )
        reply2 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply 2",
            body_rendered="<p>Reply 2</p>",
            parent_id=root.id,
        )
        thread = comments_repo.list_thread(root.id)
        assert len(thread) == 3
        bodies = [c.body for c in thread]
        assert "Root" in bodies
        assert "Reply 1" in bodies
        assert "Reply 2" in bodies

    def test_returns_nested_replies_to_replies(self, user):
        """list_thread returns root + direct replies + nested replies-to-replies."""
        ticket = _create_ticket(user)
        root = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Root",
            body_rendered="<p>Root</p>",
        )
        reply1 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply to root",
            body_rendered="<p>Reply to root</p>",
            parent_id=root.id,
        )
        reply_to_reply = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply to reply",
            body_rendered="<p>Reply to reply</p>",
            parent_id=reply1.id,
        )
        thread = comments_repo.list_thread(root.id)
        assert len(thread) == 3
        bodies = [c.body for c in thread]
        assert "Root" in bodies
        assert "Reply to root" in bodies
        assert "Reply to reply" in bodies

    def test_thread_from_nested_reply_finds_root(self, user):
        """list_thread called on a nested reply finds the root and returns full thread."""
        ticket = _create_ticket(user)
        root = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Root",
            body_rendered="<p>Root</p>",
        )
        reply1 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply to root",
            body_rendered="<p>Reply to root</p>",
            parent_id=root.id,
        )
        reply_to_reply = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply to reply",
            body_rendered="<p>Reply to reply</p>",
            parent_id=reply1.id,
        )
        # Call list_thread on the nested reply, should still return full thread
        thread = comments_repo.list_thread(reply_to_reply.id)
        assert len(thread) == 3
        bodies = [c.body for c in thread]
        assert "Root" in bodies
        assert "Reply to root" in bodies
        assert "Reply to reply" in bodies

    def test_deep_nesting_returns_all(self, user):
        """list_thread handles deeply nested reply chains."""
        ticket = _create_ticket(user)
        root = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Root",
            body_rendered="<p>Root</p>",
        )
        current_id = root.id
        for i in range(5):
            reply = comments_repo.create_comment(
                ticket_id=ticket.id,
                author_id=user.id,
                body=f"Nested level {i + 1}",
                body_rendered=f"<p>Nested level {i + 1}</p>",
                parent_id=current_id,
            )
            current_id = reply.id
        thread = comments_repo.list_thread(root.id)
        assert len(thread) == 6  # root + 5 nested replies


@pytest.mark.django_db
@pytest.mark.usefixtures("django_db_setup", "django_db_blocker")
class TestThreadRootIdComputation:
    """Tests for thread_root_id computation in list_comments."""

    def test_root_comment_has_thread_root_id_self(self, user):
        """Root comment's thread_root_id is its own id."""
        ticket = _create_ticket(user)
        root = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Root",
            body_rendered="<p>Root</p>",
        )
        comments = comments_repo.list_comments(ticket.id)
        assert len(comments) == 1
        assert comments[0].thread_root_id == root.id

    def test_direct_reply_has_thread_root_id_of_root(self, user):
        """Direct reply's thread_root_id points to root, not direct parent."""
        ticket = _create_ticket(user)
        root = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Root",
            body_rendered="<p>Root</p>",
        )
        reply = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply",
            body_rendered="<p>Reply</p>",
            parent_id=root.id,
        )
        comments = comments_repo.list_comments(ticket.id)
        reply_dto = [c for c in comments if c.parent_id == root.id][0]
        assert reply_dto.thread_root_id == root.id

    def test_nested_reply_has_thread_root_id_of_root(self, user):
        """Nested reply's thread_root_id points to root, not direct parent."""
        ticket = _create_ticket(user)
        root = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Root",
            body_rendered="<p>Root</p>",
        )
        reply1 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply 1",
            body_rendered="<p>Reply 1</p>",
            parent_id=root.id,
        )
        reply2 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply to reply",
            body_rendered="<p>Reply to reply</p>",
            parent_id=reply1.id,
        )
        comments = comments_repo.list_comments(ticket.id)
        nested = [c for c in comments if c.parent_id == reply1.id][0]
        assert nested.thread_root_id == root.id
        assert nested.parent_id == reply1.id  # direct parent preserved

    def test_multiple_threads_separate_roots(self, user):
        """Multiple threads have separate thread_root_ids."""
        ticket = _create_ticket(user)
        root1 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Root 1",
            body_rendered="<p>Root 1</p>",
        )
        root2 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Root 2",
            body_rendered="<p>Root 2</p>",
        )
        reply1 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply to root1",
            body_rendered="<p>Reply to root1</p>",
            parent_id=root1.id,
        )
        reply2 = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply to root2",
            body_rendered="<p>Reply to root2</p>",
            parent_id=root2.id,
        )
        comments = comments_repo.list_comments(ticket.id)
        reply1_dto = [c for c in comments if c.id == reply1.id][0]
        reply2_dto = [c for c in comments if c.id == reply2.id][0]
        assert reply1_dto.thread_root_id == root1.id
        assert reply2_dto.thread_root_id == root2.id


@pytest.mark.django_db
class TestParentPreviewFields:
    def test_reply_has_parent_preview_fields(self, user):
        ticket = _create_ticket(user)
        parent = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Parent body text for preview",
            body_rendered="<p>Parent body text for preview</p>",
        )
        reply = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply",
            body_rendered="<p>Reply</p>",
            parent_id=parent.id,
        )
        assert reply.parent_body_preview == "Parent body text for preview"
        assert reply.parent_author_name == user.full_name
        assert reply.parent_sequence_number == 1

    def test_top_level_has_empty_parent_fields(self, user):
        ticket = _create_ticket(user)
        comment = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Top level",
            body_rendered="<p>Top level</p>",
        )
        assert comment.parent_body_preview == ""
        assert comment.parent_author_name == ""
        assert comment.parent_sequence_number is None

    def test_deleted_parent_shows_removed_message(self, user):
        ticket = _create_ticket(user)
        parent = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Will be deleted",
            body_rendered="<p>Will be deleted</p>",
        )
        # Soft-delete the parent via ORM (no repo method for soft-delete yet)
        Comment.objects.filter(pk=parent.id).update(is_deleted=True)

        reply = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Reply to deleted",
            body_rendered="<p>Reply to deleted</p>",
            parent_id=parent.id,
        )
        assert reply.parent_body_preview == "[This comment has been removed]"
        assert reply.parent_author_name == ""
        assert reply.parent_sequence_number == 1


@pytest.mark.django_db
class TestCreateMentions:
    def test_creates_mention_rows(self, user, staff_user):
        ticket = _create_ticket(user)
        comment = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Mentioning staff",
            body_rendered="<p>Mentioning staff</p>",
        )
        count = comments_repo.create_mentions(comment.id, [staff_user.id])
        assert count == 1
        assert CommentMention.objects.filter(
            comment_id=comment.id, mentioned_user=staff_user,
        ).exists()

    def test_ignores_duplicate_mentions(self, user, staff_user):
        ticket = _create_ticket(user)
        comment = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Double mention",
            body_rendered="<p>Double mention</p>",
        )
        comments_repo.create_mentions(comment.id, [staff_user.id])
        # Second call should not raise, ignores conflicts
        count = comments_repo.create_mentions(comment.id, [staff_user.id])
        total = CommentMention.objects.filter(
            comment_id=comment.id, mentioned_user=staff_user,
        ).count()
        assert total == 1

    def test_empty_list_creates_none(self, user):
        ticket = _create_ticket(user)
        comment = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="No mentions",
            body_rendered="<p>No mentions</p>",
        )
        count = comments_repo.create_mentions(comment.id, [])
        assert count == 0
