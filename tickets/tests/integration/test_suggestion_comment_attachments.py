"""Comment attachment upload/download/validation tests (Phase 4)."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from tickets.models import SuggestionCommentAttachment
from tickets.repos.suggestion_comment_attachments_repo import create_attachment
from tickets.repos.suggestion_comments_repo import create_comment

pytestmark = pytest.mark.django_db


def _post_url(ref): return f"/tickets/suggestions/{ref}/comment/"


def _mock_storage(monkeypatch):
    class _MockAdapter:
        def upload(self, file_bytes, *, key_hint, content_type):
            return key_hint
        def get_signed_url(self, key, *, expires_seconds=900):
            return f"https://example.test/{key}"
    import tickets.views_suggestions as views_mod
    monkeypatch.setattr(views_mod, "get_storage_adapter", lambda: _MockAdapter())


def test_upload_attachment_on_comment_creation(
    org_admin_authenticated_client, suggestion, monkeypatch,
):
    _mock_storage(monkeypatch)
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    upload = SimpleUploadedFile("a.png", png_bytes, content_type="image/png")
    r = org_admin_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "with attachment",
        "attachments": upload,
    })
    assert r.status_code == 302
    assert SuggestionCommentAttachment.objects.count() == 1
    a = SuggestionCommentAttachment.objects.first()
    assert a.filename == "a.png"
    assert a.content_type == "image/png"


def test_download_attachment_via_signed_url(
    staff_authenticated_client, suggestion, staff_user, monkeypatch,
):
    _mock_storage(monkeypatch)
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="x", body_rendered="",
    )
    a = create_attachment(
        comment_id=c.id,
        filename="f.png",
        content_type="image/png",
        file_key="suggestion-comments/x/f.png",
        size_bytes=100,
    )
    r = staff_authenticated_client.get(
        f"/tickets/suggestions/{suggestion.reference_number}/comment/{c.id}/attachments/{a.id}/",
    )
    assert r.status_code == 302
    assert "example.test" in r.url


def test_attachment_validation_content_type_rejected(
    org_admin_authenticated_client, suggestion, monkeypatch,
):
    _mock_storage(monkeypatch)
    # Use a content type NOT in the allowlist (e.g., application/x-evil)
    upload = SimpleUploadedFile("evil.exe", b"MZ\x90\x00", content_type="application/x-msdownload")
    r = org_admin_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "evil",
        "attachments": upload,
    })
    assert r.status_code == 302
    assert SuggestionCommentAttachment.objects.count() == 0


def test_attachment_validation_size_limit(
    org_admin_authenticated_client, suggestion, settings, monkeypatch,
):
    _mock_storage(monkeypatch)
    # Create a "file" larger than the limit by manipulating .size attribute
    settings.ATTACHMENTS_MAX_BYTES = 100  # tiny limit for the test
    big = SimpleUploadedFile("big.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 200, content_type="image/png")
    r = org_admin_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "too big",
        "attachments": big,
    })
    assert r.status_code == 302
    assert SuggestionCommentAttachment.objects.count() == 0


def test_attachment_validation_magic_bytes(
    org_admin_authenticated_client, suggestion, monkeypatch,
):
    _mock_storage(monkeypatch)
    # Wrong magic: claim png but bytes don't start with PNG signature
    bad = SimpleUploadedFile("fake.png", b"NOTAPNG" + b"\x00" * 100, content_type="image/png")
    r = org_admin_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "fake png",
        "attachments": bad,
    })
    assert r.status_code == 302
    assert SuggestionCommentAttachment.objects.count() == 0


def test_attachment_max_count_enforced(
    org_admin_authenticated_client, suggestion, settings, monkeypatch,
):
    _mock_storage(monkeypatch)
    settings.MAX_ATTACHMENTS_PER_TICKET = 2  # tighten for test
    files = [
        SimpleUploadedFile(f"a{i}.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 50, content_type="image/png")
        for i in range(3)
    ]
    r = org_admin_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "too many",
        "attachments": files,
    })
    assert r.status_code == 302
    assert SuggestionCommentAttachment.objects.count() == 0


def test_attachment_404_on_wrong_comment_or_end_user_403(
    client, suggestion, staff_user, org_admin_user, user, monkeypatch,
):
    """Three defensive paths for the comment attachment download view."""
    _mock_storage(monkeypatch)
    # Set up: two comments, one attachment on comment A
    c_a = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="A", body_rendered="",
    )
    c_b = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="B", body_rendered="",
    )
    a = create_attachment(
        comment_id=c_a.id,
        filename="f.png",
        content_type="image/png",
        file_key="comments/a/f.png",
        size_bytes=100,
    )

    # Path 1: end_user → 403
    client.force_login(user)
    r1 = client.get(
        f"/tickets/suggestions/{suggestion.reference_number}/comment/{c_a.id}/attachments/{a.id}/",
    )
    assert r1.status_code == 403

    # Path 2: staff requesting attachment_a paired with comment B → 404
    client.force_login(staff_user)
    r2 = client.get(
        f"/tickets/suggestions/{suggestion.reference_number}/comment/{c_b.id}/attachments/{a.id}/",
    )
    assert r2.status_code == 404

    # Path 3: staff requesting correct comment+attachment → 302
    r3 = client.get(
        f"/tickets/suggestions/{suggestion.reference_number}/comment/{c_a.id}/attachments/{a.id}/",
    )
    assert r3.status_code == 302


def test_deleted_comment_attachment_blocked_for_non_staff_allowed_for_staff(
    client, suggestion, staff_user, org_admin_user, monkeypatch,
):
    """Soft-deleted comment attachments: non-staff → 404, staff → 302.

    The Phase 1 mapper scrubs body/body_rendered to empty for non-staff viewers
    on deleted comments. The attachment pipeline must enforce the same
    boundary — otherwise a non-staff viewer could still download the file
    behind a "[removed]" tombstone. Staff retain full access for moderation.
    """
    from tickets.repos.suggestion_comments_repo import soft_delete_comment
    _mock_storage(monkeypatch)
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="will be deleted", body_rendered="",
    )
    a = create_attachment(
        comment_id=c.id,
        filename="secret.png",
        content_type="image/png",
        file_key="comments/deleted/secret.png",
        size_bytes=100,
    )
    soft_delete_comment(c.id, deleter_id=staff_user.id, deleter_role="staff")

    url = f"/tickets/suggestions/{suggestion.reference_number}/comment/{c.id}/attachments/{a.id}/"

    client.force_login(org_admin_user)
    assert client.get(url).status_code == 404

    client.force_login(staff_user)
    assert client.get(url).status_code == 302


def test_deleted_comment_attachments_hidden_in_detail_view_for_non_staff(
    client, suggestion, staff_user, org_admin_user, monkeypatch,
):
    """Detail view omits attachment markup for soft-deleted comments (non-staff).

    Complements the download-view check: the `comments_with_attachments`
    context list skips attachment rows for deleted comments when the viewer
    is not staff, so no attachment download link is ever rendered in the
    tombstone card. Staff viewers still see the attachments.
    """
    from tickets.repos.suggestion_comments_repo import soft_delete_comment
    _mock_storage(monkeypatch)
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="deleted", body_rendered="<p>deleted</p>",
    )
    a = create_attachment(
        comment_id=c.id,
        filename="leaked.png",
        content_type="image/png",
        file_key="comments/leak/leaked.png",
        size_bytes=100,
    )
    soft_delete_comment(c.id, deleter_id=staff_user.id, deleter_role="staff")

    detail_url = f"/tickets/suggestions/{suggestion.reference_number}/"

    client.force_login(org_admin_user)
    r_non_staff = client.get(detail_url)
    assert r_non_staff.status_code == 200
    body_non_staff = r_non_staff.content.decode()
    assert "leaked.png" not in body_non_staff
    assert str(a.id) not in body_non_staff

    client.force_login(staff_user)
    r_staff = client.get(detail_url)
    assert r_staff.status_code == 200
    body_staff = r_staff.content.decode()
    assert "leaked.png" in body_staff
