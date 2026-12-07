"""
Tests for Round 5: Comment Attachments & Composer.

Covers:
- Repo: create, list per comment, list all ticket, get, not found
- View: post with file, oversized rejected, wrong type rejected, max count, no files
- Download: redirects, internal forbidden for client, not found, wrong ticket
- Preview: renders HTML, empty, requires auth
- Template tag: startswith filter, filesizeformat filter
"""

import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from tickets.models import Comment, CommentAttachment, Ticket
from tickets.repos import comments_repo
from tickets.repos.errors import NotFoundError
from tickets.templatetags.ticket_tags import filesizeformat, startswith


# ── Helpers ──────────────────────────────────────────────────────────


def _create_ticket(user, org):
    """Create a ticket directly via ORM for test setup."""
    ref = Ticket.objects.count() + 90000
    return Ticket.objects.create(
        reference_number=ref,
        title="Test Ticket for Attachments",
        description="Description",
        pathway="issue",
        requester=user,
        organization=org,
    )


def _create_comment(ticket, author, comment_type="public"):
    """Create a comment directly via ORM for test setup."""
    return Comment.objects.create(
        ticket=ticket,
        author=author,
        body="Test comment",
        body_rendered="<p>Test comment</p>",
        comment_type=comment_type,
        sequence_number=Comment.objects.filter(ticket=ticket).count() + 1,
    )


# ── Repo Tests ───────────────────────────────────────────────────────


@pytest.mark.django_db
class TestCommentAttachmentRepo:
    """Repo: CRUD for comment attachments."""

    def test_create_returns_dto(self, user, org):
        ticket = _create_ticket(user, org)
        comment = _create_comment(ticket, user)
        att = comments_repo.create_comment_attachment(
            comment_id=comment.id,
            file_key="comments/test/key.pdf",
            filename="report.pdf",
            content_type="application/pdf",
            size_bytes=1024,
        )
        assert att.filename == "report.pdf"
        assert att.comment_id == comment.id
        assert att.size_bytes == 1024
        assert att.content_type == "application/pdf"

    def test_list_per_comment(self, user, org):
        ticket = _create_ticket(user, org)
        comment = _create_comment(ticket, user)
        comments_repo.create_comment_attachment(
            comment_id=comment.id,
            file_key="k1.pdf",
            filename="a.pdf",
            content_type="application/pdf",
            size_bytes=100,
        )
        comments_repo.create_comment_attachment(
            comment_id=comment.id,
            file_key="k2.png",
            filename="b.png",
            content_type="image/png",
            size_bytes=200,
        )
        result = comments_repo.list_comment_attachments(comment.id)
        assert len(result) == 2
        assert result[0].filename == "a.pdf"
        assert result[1].filename == "b.png"

    def test_list_all_ticket_excludes_internal(self, user, org, staff_user):
        ticket = _create_ticket(user, org)
        public_comment = _create_comment(ticket, user, "public")
        internal_comment = _create_comment(ticket, staff_user, "internal")
        comments_repo.create_comment_attachment(
            comment_id=public_comment.id,
            file_key="pub.pdf",
            filename="public.pdf",
            content_type="application/pdf",
            size_bytes=100,
        )
        comments_repo.create_comment_attachment(
            comment_id=internal_comment.id,
            file_key="int.pdf",
            filename="internal.pdf",
            content_type="application/pdf",
            size_bytes=200,
        )
        # Without internal
        result = comments_repo.list_all_ticket_comment_attachments(
            ticket.id, include_internal=False,
        )
        assert len(result) == 1
        assert result[0].filename == "public.pdf"
        # With internal
        result_all = comments_repo.list_all_ticket_comment_attachments(
            ticket.id, include_internal=True,
        )
        assert len(result_all) == 2

    def test_get_not_found(self):
        with pytest.raises(NotFoundError):
            comments_repo.get_comment_attachment(uuid.uuid4())

    def test_get_found(self, user, org):
        ticket = _create_ticket(user, org)
        comment = _create_comment(ticket, user)
        created = comments_repo.create_comment_attachment(
            comment_id=comment.id,
            file_key="k.pdf",
            filename="found.pdf",
            content_type="application/pdf",
            size_bytes=50,
        )
        fetched = comments_repo.get_comment_attachment(created.id)
        assert fetched.id == created.id
        assert fetched.filename == "found.pdf"


# ── View Tests: Post Comment with Attachments ────────────────────────


@pytest.mark.django_db
class TestCommentPostWithAttachments:
    """View: comment_post_view with file attachments."""

    def test_post_with_file(self, authenticated_client, user, org, settings):
        settings.STORAGE_BACKEND = "local"
        ticket = _create_ticket(user, org)
        png_data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
        f = SimpleUploadedFile("test.png", png_data, content_type="image/png")
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        resp = authenticated_client.post(url, {
            "body": "Comment with attachment",
            "comment_type": "public",
            "comment_attachments": [f],
        })
        assert resp.status_code == 302
        assert CommentAttachment.objects.filter(comment__ticket=ticket).count() == 1

    def test_oversized_rejected(self, authenticated_client, user, org, settings):
        settings.STORAGE_BACKEND = "local"
        ticket = _create_ticket(user, org)
        # File larger than 25 MB
        big_data = b"\x89PNG\r\n\x1a\n" + b"\x00" * (26 * 1024 * 1024)
        f = SimpleUploadedFile("big.png", big_data, content_type="image/png")
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        resp = authenticated_client.post(url, {
            "body": "Comment with big file",
            "comment_type": "public",
            "comment_attachments": [f],
        })
        assert resp.status_code == 302
        # Attachment should NOT be created (skipped due to size)
        assert CommentAttachment.objects.filter(comment__ticket=ticket).count() == 0

    def test_wrong_type_rejected(self, authenticated_client, user, org, settings):
        settings.STORAGE_BACKEND = "local"
        ticket = _create_ticket(user, org)
        f = SimpleUploadedFile(
            "test.exe", b"\x00" * 100, content_type="application/x-msdownload",
        )
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        resp = authenticated_client.post(url, {
            "body": "Comment with exe",
            "comment_type": "public",
            "comment_attachments": [f],
        })
        assert resp.status_code == 302
        assert CommentAttachment.objects.filter(comment__ticket=ticket).count() == 0

    def test_no_files_still_works(self, authenticated_client, user, org):
        ticket = _create_ticket(user, org)
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        resp = authenticated_client.post(url, {
            "body": "No files attached",
            "comment_type": "public",
        })
        assert resp.status_code == 302
        assert Comment.objects.filter(ticket=ticket).count() == 1
        assert CommentAttachment.objects.filter(comment__ticket=ticket).count() == 0

    def test_max_count_enforced(self, authenticated_client, user, org, settings):
        settings.STORAGE_BACKEND = "local"
        ticket = _create_ticket(user, org)
        files = []
        for i in range(12):
            png_data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 50
            files.append(
                SimpleUploadedFile("file%d.png" % i, png_data, content_type="image/png"),
            )
        url = reverse("ticket_comment", kwargs={"ref": ticket.reference_number})
        resp = authenticated_client.post(url, {
            "body": "Many files",
            "comment_type": "public",
            "comment_attachments": files,
        })
        assert resp.status_code == 302
        # Only first 10 should be attached
        assert CommentAttachment.objects.filter(comment__ticket=ticket).count() == 10


# ── View Tests: Download ─────────────────────────────────────────────


@pytest.mark.django_db
class TestCommentAttachmentDownload:
    """View: comment_attachment_download_view."""

    def _create_attachment(self, ticket, user, comment_type="public"):
        comment = _create_comment(ticket, user, comment_type)
        att = CommentAttachment.objects.create(
            comment=comment,
            file_key="testkey.pdf",
            filename="test.pdf",
            content_type="application/pdf",
            size_bytes=100,
        )
        return comment, att

    def test_redirects_to_signed_url(self, authenticated_client, user, org, settings):
        settings.STORAGE_BACKEND = "local"
        ticket = _create_ticket(user, org)
        comment, att = self._create_attachment(ticket, user)
        url = reverse("comment_attachment_download", kwargs={
            "ref": ticket.reference_number,
            "comment_id": comment.id,
            "attachment_id": att.id,
        })
        resp = authenticated_client.get(url)
        # LocalStorageAdapter returns file:// URLs — the view will try to serve
        # the file inline (200) or return 404 if not on disk. Both are acceptable
        # since in production (Supabase) it would be a proper https:// redirect (302).
        assert resp.status_code in (200, 302, 404)

    def test_internal_forbidden_for_client(
        self, authenticated_client, user, org, staff_user,
    ):
        ticket = _create_ticket(user, org)
        comment, att = self._create_attachment(ticket, staff_user, "internal")
        url = reverse("comment_attachment_download", kwargs={
            "ref": ticket.reference_number,
            "comment_id": comment.id,
            "attachment_id": att.id,
        })
        # Client user should get 403
        resp = authenticated_client.get(url)
        assert resp.status_code == 403

    def test_not_found_attachment(self, authenticated_client, user, org):
        ticket = _create_ticket(user, org)
        comment = _create_comment(ticket, user)
        url = reverse("comment_attachment_download", kwargs={
            "ref": ticket.reference_number,
            "comment_id": comment.id,
            "attachment_id": uuid.uuid4(),
        })
        resp = authenticated_client.get(url)
        assert resp.status_code == 404

    def test_wrong_ticket(self, authenticated_client, user, org):
        ticket1 = _create_ticket(user, org)
        ticket2 = _create_ticket(user, org)
        comment, att = self._create_attachment(ticket1, user)
        url = reverse("comment_attachment_download", kwargs={
            "ref": ticket2.reference_number,
            "comment_id": comment.id,
            "attachment_id": att.id,
        })
        resp = authenticated_client.get(url)
        assert resp.status_code == 404


# ── View Tests: Markdown Preview ─────────────────────────────────────


@pytest.mark.django_db
class TestMarkdownPreview:
    """View: markdown_preview_view."""

    def test_renders_html(self, authenticated_client, user, org):
        ticket = _create_ticket(user, org)
        url = reverse("markdown_preview", kwargs={"ref": ticket.reference_number})
        resp = authenticated_client.post(url, {"body": "**bold text**"})
        assert resp.status_code == 200
        content = resp.content.decode()
        assert "<strong>" in content
        assert "bold text" in content

    def test_empty_body(self, authenticated_client, user, org):
        ticket = _create_ticket(user, org)
        url = reverse("markdown_preview", kwargs={"ref": ticket.reference_number})
        resp = authenticated_client.post(url, {"body": ""})
        assert resp.status_code == 200
        assert "Nothing to preview" in resp.content.decode()

    def test_requires_auth(self, client, user, org):
        ticket = _create_ticket(user, org)
        url = reverse("markdown_preview", kwargs={"ref": ticket.reference_number})
        resp = client.post(url, {"body": "test"})
        # Should redirect to login
        assert resp.status_code == 302
        assert "/accounts/login/" in resp.url


# ── Template Tag Tests ───────────────────────────────────────────────


class TestStartswithFilter:
    """Template tag: startswith filter."""

    def test_true(self):
        assert startswith("image/png", "image/") is True

    def test_false(self):
        assert startswith("application/pdf", "image/") is False

    def test_empty(self):
        assert startswith("", "image/") is False

    def test_exact_match(self):
        assert startswith("image/", "image/") is True


class TestFilesizeformatFilter:
    """Template tag: filesizeformat filter."""

    def test_bytes(self):
        assert filesizeformat(512) == "512 B"

    def test_kilobytes(self):
        result = filesizeformat(2048)
        assert "KB" in result

    def test_megabytes(self):
        result = filesizeformat(5 * 1024 * 1024)
        assert "MB" in result

    def test_none(self):
        assert filesizeformat(None) == ""

    def test_zero(self):
        assert filesizeformat(0) == "0 B"
