"""Integration tests for suggestion comment views (Phase 4)."""

import pytest

from tickets.models import (
    SuggestionComment,
    SuggestionCommentVersion,
    SuggestionEvent,
)
from tickets.repos.suggestion_comments_repo import create_comment

pytestmark = pytest.mark.django_db


def _post_url(ref): return f"/tickets/suggestions/{ref}/comment/"
def _edit_url(ref, cid): return f"/tickets/suggestions/{ref}/comment/{cid}/edit/"
def _delete_url(ref, cid): return f"/tickets/suggestions/{ref}/comment/{cid}/delete/"


def test_post_comment_staff_timeline_left(
    staff_authenticated_client, suggestion,
):
    r = staff_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "Staff comment",
    })
    assert r.status_code == 302
    c = SuggestionComment.objects.get(suggestion_id=suggestion.id)
    assert c.timeline_side == "left"
    assert c.body == "Staff comment"


def test_post_comment_org_admin_timeline_right(
    org_admin_authenticated_client, suggestion,
):
    r = org_admin_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "Org admin comment",
    })
    assert r.status_code == 302
    c = SuggestionComment.objects.get(suggestion_id=suggestion.id)
    assert c.timeline_side == "right"


def test_post_comment_end_user_403(authenticated_client, suggestion):
    r = authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "Should be blocked",
    })
    assert r.status_code == 403


def test_post_comment_validates_body_length(
    org_admin_authenticated_client, suggestion,
):
    # Empty body
    r1 = org_admin_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "",
    })
    assert r1.status_code == 302  # redirect with flash message
    assert SuggestionComment.objects.filter(suggestion_id=suggestion.id).count() == 0

    # Oversized body
    r2 = org_admin_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "x" * 50_001,
    })
    assert r2.status_code == 302
    assert SuggestionComment.objects.filter(suggestion_id=suggestion.id).count() == 0


def test_post_comment_with_attachments(
    org_admin_authenticated_client, suggestion, monkeypatch,
):
    from django.core.files.uploadedfile import SimpleUploadedFile

    # Mock storage adapter
    class _MockAdapter:
        def upload(self, file_bytes, *, key_hint, content_type):
            return key_hint
        def get_signed_url(self, key, *, expires_seconds=900):
            return f"https://example.test/{key}"
    import tickets.views_suggestions as views_mod
    monkeypatch.setattr(views_mod, "get_storage_adapter", lambda: _MockAdapter())

    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    upload = SimpleUploadedFile("test.png", png_bytes, content_type="image/png")
    r = org_admin_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "with attachment",
        "attachments": upload,
    })
    assert r.status_code == 302
    c = SuggestionComment.objects.get(suggestion_id=suggestion.id)
    from tickets.models import SuggestionCommentAttachment
    assert SuggestionCommentAttachment.objects.filter(comment_id=c.id).count() == 1


def test_post_comment_renders_markdown(
    org_admin_authenticated_client, suggestion,
):
    r = org_admin_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "**bold** text",
    })
    assert r.status_code == 302
    c = SuggestionComment.objects.get(suggestion_id=suggestion.id)
    assert "<strong>bold</strong>" in c.body_rendered


def test_post_comment_sequence_number_atomic_per_suggestion(
    staff_authenticated_client, suggestion,
):
    for i in range(3):
        staff_authenticated_client.post(_post_url(suggestion.reference_number), {
            "body": f"comment {i}",
        })
    seqs = list(
        SuggestionComment.objects
        .filter(suggestion_id=suggestion.id)
        .order_by("sequence_number")
        .values_list("sequence_number", flat=True)
    )
    assert seqs == [1, 2, 3]


def test_post_comment_with_parent_id_creates_reply(
    staff_authenticated_client, suggestion, staff_user,
):
    parent = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="parent", body_rendered="",
    )
    r = staff_authenticated_client.post(_post_url(suggestion.reference_number), {
        "body": "reply",
        "parent_id": str(parent.id),
    })
    assert r.status_code == 302
    reply = SuggestionComment.objects.get(body="reply")
    assert reply.parent_id == parent.id


def test_edit_own_comment(
    org_admin_authenticated_client, suggestion, org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="original", body_rendered="<p>original</p>",
    )
    r = org_admin_authenticated_client.post(
        _edit_url(suggestion.reference_number, c.id),
        {"body": "edited"},
    )
    assert r.status_code == 302
    refreshed = SuggestionComment.objects.get(pk=c.id)
    assert refreshed.body == "edited"


def test_edit_own_comment_creates_version_snapshot(
    org_admin_authenticated_client, suggestion, org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="v1", body_rendered="",
    )
    org_admin_authenticated_client.post(
        _edit_url(suggestion.reference_number, c.id),
        {"body": "v2"},
    )
    versions = SuggestionCommentVersion.objects.filter(comment_id=c.id)
    assert versions.count() == 1
    assert versions.first().body == "v1"


def test_staff_can_edit_any_comment(
    staff_authenticated_client, suggestion, org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="org admin's", body_rendered="",
    )
    r = staff_authenticated_client.post(
        _edit_url(suggestion.reference_number, c.id),
        {"body": "staff edited"},
    )
    assert r.status_code == 302
    refreshed = SuggestionComment.objects.get(pk=c.id)
    assert refreshed.body == "staff edited"


def test_org_admin_cannot_edit_others_comment(
    client, suggestion, org_admin_user, second_org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=second_org_admin_user.id,
        body="not yours", body_rendered="",
    )
    client.force_login(org_admin_user)
    r = client.post(
        _edit_url(suggestion.reference_number, c.id),
        {"body": "trying to edit"},
    )
    assert r.status_code == 403
    refreshed = SuggestionComment.objects.get(pk=c.id)
    assert refreshed.body == "not yours"


def test_delete_own_comment(
    org_admin_authenticated_client, suggestion, org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="delete me", body_rendered="",
    )
    r = org_admin_authenticated_client.post(
        _delete_url(suggestion.reference_number, c.id),
    )
    assert r.status_code == 302
    refreshed = SuggestionComment.objects.get(pk=c.id)
    assert refreshed.is_deleted is True


def test_staff_can_delete_any_comment(
    staff_authenticated_client, suggestion, org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="someone elses", body_rendered="",
    )
    r = staff_authenticated_client.post(
        _delete_url(suggestion.reference_number, c.id),
    )
    assert r.status_code == 302
    refreshed = SuggestionComment.objects.get(pk=c.id)
    assert refreshed.is_deleted is True


def test_delete_comment_preserves_thread(
    staff_authenticated_client, suggestion, staff_user, org_admin_user,
):
    parent = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="parent", body_rendered="",
    )
    child = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="child", body_rendered="",
        parent_id=parent.id,
    )
    staff_authenticated_client.post(
        _delete_url(suggestion.reference_number, parent.id),
    )
    child_refreshed = SuggestionComment.objects.get(pk=child.id)
    assert child_refreshed.parent_id == parent.id
