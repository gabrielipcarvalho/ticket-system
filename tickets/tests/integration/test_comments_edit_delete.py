"""
Integration tests for comment editing and deletion in comments_repo.

DB-backed tests — requires @pytest.mark.django_db.
"""

import pytest
from django.utils import timezone

from tickets.models import Comment, CommentVersion, Ticket
from tickets.repos import comments_repo
from tickets.repos.errors import NotFoundError, StaleUpdateError
from tickets.services.comment_rendering import render_markdown


@pytest.fixture
def ticket(org, user):
    """Create a basic ticket for testing."""
    return Ticket.objects.create(
        reference_number=99990001,
        title="Test Ticket",
        description="Test description",
        pathway="issue",
        status="new",
        urgency="medium",
        requester=user,
        organization=org,
    )


@pytest.fixture
def comment(ticket, user):
    """Create a basic public comment."""
    return comments_repo.create_comment(
        ticket_id=ticket.id,
        author_id=user.id,
        body="Original body",
        body_rendered=render_markdown("Original body"),
        comment_type="public",
    )


@pytest.mark.django_db
class TestEditComment:
    """Tests for comments_repo.edit_comment()."""

    def test_edit_creates_version(self, comment, staff_user):
        """Editing a comment creates a CommentVersion with the old body."""
        updated = comments_repo.edit_comment(
            comment.id,
            "Updated body",
            render_markdown("Updated body"),
            staff_user.id,
        )
        assert updated.body == "Updated body"
        assert updated.is_edited is True

        versions = comments_repo.list_comment_versions(comment.id)
        assert len(versions) == 1
        assert versions[0].version_number == 1
        assert versions[0].body == "Original body"
        assert versions[0].edited_by_id == staff_user.id

    def test_multiple_edits_increment_version(self, comment, staff_user):
        """Multiple edits create sequential version numbers."""
        comments_repo.edit_comment(
            comment.id, "Edit 1", render_markdown("Edit 1"), staff_user.id,
        )
        comments_repo.edit_comment(
            comment.id, "Edit 2", render_markdown("Edit 2"), staff_user.id,
        )

        versions = comments_repo.list_comment_versions(comment.id)
        assert len(versions) == 2
        assert versions[0].version_number == 1
        assert versions[0].body == "Original body"
        assert versions[1].version_number == 2
        assert versions[1].body == "Edit 1"

    def test_edit_updates_body_rendered(self, comment, staff_user):
        """Edit re-renders the markdown body."""
        updated = comments_repo.edit_comment(
            comment.id,
            "**bold text**",
            render_markdown("**bold text**"),
            staff_user.id,
        )
        assert "<strong>bold text</strong>" in updated.body_rendered

    def test_stale_update_raises(self, comment, staff_user):
        """StaleUpdateError raised when expected_updated_at does not match."""
        old_time = timezone.now().replace(year=2020)
        with pytest.raises(StaleUpdateError):
            comments_repo.edit_comment(
                comment.id,
                "New body",
                render_markdown("New body"),
                staff_user.id,
                expected_updated_at=old_time,
            )

    def test_nonexistent_comment_raises(self, staff_user):
        """NotFoundError raised for nonexistent comment."""
        import uuid
        with pytest.raises(NotFoundError):
            comments_repo.edit_comment(
                uuid.uuid4(),
                "Body",
                render_markdown("Body"),
                staff_user.id,
            )

    def test_retroactive_parent_assignment(self, ticket, user, comment, staff_user):
        """Edit can retroactively assign a parent_id."""
        reply = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="A reply",
            body_rendered=render_markdown("A reply"),
        )
        updated = comments_repo.edit_comment(
            reply.id,
            "A reply updated",
            render_markdown("A reply updated"),
            staff_user.id,
            new_parent_id=comment.id,
        )
        assert updated.parent_id == comment.id

    def test_retroactive_parent_preserves_direct_parent(self, ticket, user, comment, staff_user):
        """Retroactive parent assignment preserves direct parent (no root normalization)."""
        reply = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="A reply",
            body_rendered=render_markdown("A reply"),
            parent_id=comment.id,
        )
        third = comments_repo.create_comment(
            ticket_id=ticket.id,
            author_id=user.id,
            body="Third",
            body_rendered=render_markdown("Third"),
        )
        # Set third's parent to reply — preserves direct parent
        updated = comments_repo.edit_comment(
            third.id,
            "Third updated",
            render_markdown("Third updated"),
            staff_user.id,
            new_parent_id=reply.id,
        )
        assert updated.parent_id == reply.id  # direct parent preserved


@pytest.mark.django_db
class TestSoftDeleteComment:
    """Tests for comments_repo.soft_delete_comment()."""

    def test_soft_delete_sets_fields(self, comment, user):
        """Soft delete sets is_deleted, deleted_by_id, deleted_by_role, deleted_at."""
        comments_repo.soft_delete_comment(
            comment.id, deleter_id=user.id, deleter_role="end_user",
        )
        refreshed = comments_repo.get_comment(comment.id)
        assert refreshed.is_deleted is True
        assert refreshed.deleted_by_id == user.id
        assert refreshed.deleted_by_role == "end_user"
        assert refreshed.deleted_at is not None

    def test_soft_delete_nonexistent_raises(self):
        """NotFoundError raised for nonexistent comment."""
        import uuid
        with pytest.raises(NotFoundError):
            comments_repo.soft_delete_comment(
                uuid.uuid4(), deleter_id=uuid.uuid4(), deleter_role="admin",
            )


@pytest.mark.django_db
class TestHardDeleteComment:
    """Tests for comments_repo.hard_delete_comment()."""

    def test_hard_delete_removes_row(self, comment):
        """Hard delete removes the comment from the DB."""
        comment_id = comment.id
        comments_repo.hard_delete_comment(comment_id)
        with pytest.raises(NotFoundError):
            comments_repo.get_comment(comment_id)

    def test_hard_delete_cascades_versions(self, comment, staff_user):
        """Hard delete cascades to CommentVersion rows."""
        comments_repo.edit_comment(
            comment.id, "Edited", render_markdown("Edited"), staff_user.id,
        )
        assert CommentVersion.objects.filter(comment_id=comment.id).count() == 1
        comments_repo.hard_delete_comment(comment.id)
        assert CommentVersion.objects.filter(comment_id=comment.id).count() == 0

    def test_hard_delete_nonexistent_raises(self):
        """NotFoundError raised for nonexistent comment."""
        import uuid
        with pytest.raises(NotFoundError):
            comments_repo.hard_delete_comment(uuid.uuid4())


@pytest.mark.django_db
class TestListCommentVersions:
    """Tests for comments_repo.list_comment_versions()."""

    def test_no_versions_returns_empty(self, comment):
        """No versions returns empty list."""
        versions = comments_repo.list_comment_versions(comment.id)
        assert versions == []

    def test_versions_ordered_by_number(self, comment, staff_user):
        """Versions are returned ordered by version_number."""
        comments_repo.edit_comment(
            comment.id, "V2", render_markdown("V2"), staff_user.id,
        )
        comments_repo.edit_comment(
            comment.id, "V3", render_markdown("V3"), staff_user.id,
        )
        versions = comments_repo.list_comment_versions(comment.id)
        assert len(versions) == 2
        assert versions[0].version_number < versions[1].version_number
