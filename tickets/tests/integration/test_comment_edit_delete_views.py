"""
Integration tests for comment edit/delete/version views and description edit views.

DB-backed tests — requires @pytest.mark.django_db.
"""

import uuid

import pytest
from django.test import Client

from tickets.models import Comment, CommentVersion, DescriptionVersion, Ticket
from tickets.repos import comments_repo
from tickets.services.comment_rendering import render_markdown


@pytest.fixture
def ticket(org, user):
    """Create a basic ticket for testing."""
    return Ticket.objects.create(
        reference_number=99990003,
        title="View Test Ticket",
        description="Test description",
        pathway="issue",
        status="new",
        urgency="medium",
        requester=user,
        organization=org,
    )


@pytest.fixture
def user_comment(ticket, user):
    """Comment authored by the regular user."""
    return comments_repo.create_comment(
        ticket_id=ticket.id,
        author_id=user.id,
        body="User comment body",
        body_rendered=render_markdown("User comment body"),
        comment_type="public",
    )


@pytest.fixture
def staff_comment(ticket, staff_user):
    """Comment authored by a staff user."""
    return comments_repo.create_comment(
        ticket_id=ticket.id,
        author_id=staff_user.id,
        body="Staff comment body",
        body_rendered=render_markdown("Staff comment body"),
        comment_type="public",
    )


# ── Comment Edit Views ──────────────────────────────────────────────


@pytest.mark.django_db
class TestCommentEditView:
    """Tests for comment_edit_view."""

    def test_owner_can_edit_own_comment(self, authenticated_client, ticket, user_comment):
        """Owner can edit their own comment."""
        url = f"/tickets/detail/{ticket.reference_number}/comment/{user_comment.id}/edit/"
        resp = authenticated_client.post(url, {"body": "Edited by owner"})
        assert resp.status_code == 302
        refreshed = comments_repo.get_comment(user_comment.id)
        assert refreshed.body == "Edited by owner"
        assert refreshed.is_edited is True

    def test_staff_cannot_edit_others_public_comment(self, staff_authenticated_client, ticket, user_comment):
        """Staff cannot edit another user's comment (author-only editing)."""
        url = f"/tickets/detail/{ticket.reference_number}/comment/{user_comment.id}/edit/"
        resp = staff_authenticated_client.post(url, {"body": "Edited by staff"})
        assert resp.status_code == 403
        refreshed = comments_repo.get_comment(user_comment.id)
        assert refreshed.body != "Edited by staff"

    def test_non_authorized_gets_403(self, ticket, user_comment, second_org_user):
        """User from different org cannot edit another user's comment."""
        client = Client()
        client.force_login(second_org_user)
        url = f"/tickets/detail/{ticket.reference_number}/comment/{user_comment.id}/edit/"
        resp = client.post(url, {"body": "Hacked"})
        # Non-authorized user cannot even access the ticket — gets 404
        assert resp.status_code == 404

    def test_edit_creates_version(self, authenticated_client, ticket, user_comment):
        """Editing creates a version snapshot."""
        url = f"/tickets/detail/{ticket.reference_number}/comment/{user_comment.id}/edit/"
        authenticated_client.post(url, {"body": "Edited body"})
        versions = comments_repo.list_comment_versions(user_comment.id)
        assert len(versions) == 1
        assert versions[0].body == "User comment body"

    def test_empty_body_rejected(self, authenticated_client, ticket, user_comment):
        """Empty body is rejected with redirect."""
        url = f"/tickets/detail/{ticket.reference_number}/comment/{user_comment.id}/edit/"
        resp = authenticated_client.post(url, {"body": ""})
        assert resp.status_code == 302
        refreshed = comments_repo.get_comment(user_comment.id)
        assert refreshed.body == "User comment body"  # unchanged


# ── Comment Delete Views ─────────────────────────────────────────────


@pytest.mark.django_db
class TestCommentDeleteView:
    """Tests for comment_delete_view."""

    def test_admin_hard_delete(self, admin_authenticated_client, ticket, user_comment):
        """Admin hard-deletes the comment entirely."""
        url = f"/tickets/detail/{ticket.reference_number}/comment/{user_comment.id}/delete/"
        resp = admin_authenticated_client.post(url)
        assert resp.status_code == 302
        assert not Comment.objects.filter(pk=user_comment.id).exists()

    def test_owner_soft_delete(self, authenticated_client, ticket, user_comment):
        """Owner soft-deletes their own comment."""
        url = f"/tickets/detail/{ticket.reference_number}/comment/{user_comment.id}/delete/"
        resp = authenticated_client.post(url)
        assert resp.status_code == 302
        refreshed = comments_repo.get_comment(user_comment.id)
        assert refreshed.is_deleted is True
        assert refreshed.deleted_by_role == "end_user"

    def test_non_authorized_gets_404(self, ticket, user_comment, second_org_user):
        """User from different org cannot delete."""
        client = Client()
        client.force_login(second_org_user)
        url = f"/tickets/detail/{ticket.reference_number}/comment/{user_comment.id}/delete/"
        resp = client.post(url)
        assert resp.status_code == 404


# ── Description Edit Views ───────────────────────────────────────────


@pytest.mark.django_db
class TestDescriptionEditView:
    """Tests for description_edit_view."""

    def test_requester_can_edit_description(self, authenticated_client, ticket):
        """Requester can edit their ticket's description."""
        url = f"/tickets/detail/{ticket.reference_number}/description/edit/"
        resp = authenticated_client.post(url, {"description": "Updated description"})
        assert resp.status_code == 302
        ticket.refresh_from_db()
        assert ticket.description == "Updated description"
        assert DescriptionVersion.objects.filter(ticket_id=ticket.id).count() == 1

    def test_staff_can_edit_description(self, staff_authenticated_client, ticket):
        """Staff can edit any ticket's description."""
        url = f"/tickets/detail/{ticket.reference_number}/description/edit/"
        resp = staff_authenticated_client.post(url, {"description": "Staff updated"})
        assert resp.status_code == 302
        ticket.refresh_from_db()
        assert ticket.description == "Staff updated"

    def test_other_end_user_gets_403(self, ticket, second_org_user):
        """End user who is not the requester gets 404 (no access to ticket)."""
        client = Client()
        client.force_login(second_org_user)
        url = f"/tickets/detail/{ticket.reference_number}/description/edit/"
        resp = client.post(url, {"description": "Hacked"})
        assert resp.status_code == 404
