"""Integration tests for Suggestion CRUD views (Phase 3): create, edit,
delete, transition, vote toggle, and attachment download."""

import pytest
from django.test import override_settings

from tickets.models import (
    Suggestion,
    SuggestionDescriptionVersion,
    SuggestionEvent,
    SuggestionVote,
)
from tickets.repos.suggestion_attachments_repo import create_attachment
from tickets.repos.suggestion_comments_repo import create_comment
from tickets.repos.suggestion_votes_repo import vote_on_suggestion
from tickets.repos.suggestions_repo import create_suggestion, transition_suggestion

pytestmark = pytest.mark.django_db


def _detail_url(ref): return f"/tickets/suggestions/{ref}/"
def _edit_url(ref): return f"/tickets/suggestions/{ref}/edit/"
def _delete_url(ref): return f"/tickets/suggestions/{ref}/delete/"
def _transition_url(ref): return f"/tickets/suggestions/{ref}/transition/"
def _vote_url(ref): return f"/tickets/suggestions/{ref}/vote/"

CREATE_URL = "/tickets/suggestions/new/"


# ─── Create (5 tests) ─────────────────────────────────────────────────


def test_create_view_GET_renders_form(staff_authenticated_client):
    r = staff_authenticated_client.get(CREATE_URL)
    assert r.status_code == 200
    html = r.content.decode("utf-8")
    assert "New Suggestion" in html
    assert 'name="title"' in html
    assert 'name="body"' in html


def test_create_view_POST_creates_suggestion_and_redirects_to_detail(
    org_admin_authenticated_client,
):
    r = org_admin_authenticated_client.post(CREATE_URL, {
        "title": "My new suggestion",
        "body": "This would be a great feature.",
    })
    assert r.status_code == 302
    assert "/tickets/suggestions/" in r.url
    assert Suggestion.objects.filter(title="My new suggestion").exists()


@override_settings(STORAGE_BACKEND="local")
def test_create_view_POST_with_attachments_persists_rows(
    org_admin_authenticated_client, org_admin_user,
):
    """Smoke test the attachment upload pipeline.

    Uses local storage so no Supabase round-trip. The upload helper writes to
    a tmp dir managed by the LocalStorageAdapter.
    """
    from django.core.files.uploadedfile import SimpleUploadedFile

    # PNG magic bytes (89 50 4E 47 0D 0A 1A 0A)
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    upload = SimpleUploadedFile("test.png", png_bytes, content_type="image/png")
    r = org_admin_authenticated_client.post(CREATE_URL, {
        "title": "With attachment",
        "body": "see image",
        "attachments": upload,
    })
    assert r.status_code == 302
    s = Suggestion.objects.get(title="With attachment")
    from tickets.models import SuggestionAttachment
    assert SuggestionAttachment.objects.filter(suggestion_id=s.id).count() == 1


def test_create_view_POST_validation_errors(org_admin_authenticated_client):
    """Parametrized: missing/oversized title and body produce errors."""
    cases = [
        ({"title": "", "body": "body"}, "title"),
        ({"title": "x" * 301, "body": "body"}, "title"),
        ({"title": "ok", "body": ""}, "body"),
        ({"title": "ok", "body": "x" * 50_001}, "body"),
    ]
    for payload, expected_field in cases:
        r = org_admin_authenticated_client.post(CREATE_URL, payload)
        assert r.status_code == 400
        html = r.content.decode("utf-8")
        assert expected_field in html.lower() or "required" in html.lower() or "characters" in html.lower()


def test_create_view_end_user_403(authenticated_client):
    r = authenticated_client.get(CREATE_URL)
    assert r.status_code == 403


# ─── Edit (4 tests) ───────────────────────────────────────────────────


def test_edit_view_POST_updates_title_and_body_and_redirects(
    org_admin_authenticated_client, suggestion,
):
    r = org_admin_authenticated_client.post(_edit_url(suggestion.reference_number), {
        "title": "Updated title",
        "body": "Updated body content.",
        "expected_updated_at": suggestion.updated_at.isoformat(),
    })
    assert r.status_code == 302
    s = Suggestion.objects.get(pk=suggestion.id)
    assert s.title == "Updated title"
    assert s.body == "Updated body content."


def test_edit_view_creates_description_version_snapshot_of_old_body(
    org_admin_authenticated_client, suggestion,
):
    old_body = suggestion.body
    r = org_admin_authenticated_client.post(_edit_url(suggestion.reference_number), {
        "title": suggestion.title,
        "body": "New body.",
        "expected_updated_at": suggestion.updated_at.isoformat(),
    })
    assert r.status_code == 302
    versions = SuggestionDescriptionVersion.objects.filter(suggestion_id=suggestion.id)
    assert versions.count() == 1
    assert versions.first().body == old_body


def test_edit_view_locked_after_comments_exist_for_org_admin(
    org_admin_authenticated_client, suggestion, staff_user,
):
    create_comment(
        suggestion_id=suggestion.id, author_id=staff_user.id,
        body="hi", body_rendered="",
    )
    r = org_admin_authenticated_client.post(_edit_url(suggestion.reference_number), {
        "title": "Should be blocked",
        "body": "x",
        "expected_updated_at": suggestion.updated_at.isoformat(),
    })
    assert r.status_code == 403


def test_edit_view_optimistic_lock_enforced(
    org_admin_authenticated_client, suggestion,
):
    # Use a stale expected_updated_at
    r = org_admin_authenticated_client.post(_edit_url(suggestion.reference_number), {
        "title": "stale",
        "body": "stale body",
        "expected_updated_at": "2020-01-01T00:00:00+00:00",
    })
    # On stale lock, view redirects to detail with a flash message
    assert r.status_code == 302
    s = Suggestion.objects.get(pk=suggestion.id)
    assert s.title != "stale"  # Original title preserved


# ─── Delete (2 tests) ─────────────────────────────────────────────────


def test_delete_view_soft_deletes_and_redirects_to_board(
    org_admin_authenticated_client, suggestion,
):
    r = org_admin_authenticated_client.post(_delete_url(suggestion.reference_number))
    assert r.status_code == 302
    s = Suggestion.objects.get(pk=suggestion.id)
    assert s.is_deleted is True


def test_delete_view_end_user_or_org_admin_with_comments_403(
    org_admin_authenticated_client, suggestion, staff_user,
):
    create_comment(
        suggestion_id=suggestion.id, author_id=staff_user.id,
        body="locks edit/delete", body_rendered="",
    )
    r = org_admin_authenticated_client.post(_delete_url(suggestion.reference_number))
    assert r.status_code == 403


# ─── Transition (3 tests) ─────────────────────────────────────────────


def test_transition_view_staff_open_to_planning_clears_votes_and_snapshots_metadata(
    staff_authenticated_client, suggestion_with_votes,
):
    assert SuggestionVote.objects.filter(
        suggestion_id=suggestion_with_votes.id,
    ).count() == 3
    r = staff_authenticated_client.post(
        _transition_url(suggestion_with_votes.reference_number),
        {"new_status": "planning"},
    )
    assert r.status_code == 302
    # Votes cleared
    assert SuggestionVote.objects.filter(
        suggestion_id=suggestion_with_votes.id,
    ).count() == 0
    # Event metadata snapshot
    event = SuggestionEvent.objects.get(
        suggestion_id=suggestion_with_votes.id, action="status_changed",
    )
    assert event.metadata["vote_count_before_clear"] == 3
    assert len(event.metadata["voter_user_ids"]) == 3


def test_transition_view_org_admin_403(org_admin_authenticated_client, suggestion):
    r = org_admin_authenticated_client.post(
        _transition_url(suggestion.reference_number),
        {"new_status": "planning"},
    )
    assert r.status_code == 403


def test_transition_view_invalid_transition_redirects_with_error(
    staff_authenticated_client, suggestion,
):
    # open → shipped is not a valid transition
    r = staff_authenticated_client.post(
        _transition_url(suggestion.reference_number),
        {"new_status": "shipped"},
    )
    assert r.status_code == 302
    s = Suggestion.objects.get(pk=suggestion.id)
    assert s.status == "open"  # Status unchanged


# ─── Vote toggle (3 tests) ────────────────────────────────────────────


def test_vote_toggle_creates_vote_and_moves_atomically(
    client, org_admin_user,
):
    a = create_suggestion(
        title="A", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    b = create_suggestion(
        title="B", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    client.force_login(org_admin_user)
    # Vote on A
    r1 = client.post(_vote_url(a.reference_number))
    assert r1.status_code == 302
    assert SuggestionVote.objects.filter(
        user_id=org_admin_user.id, suggestion_id=a.id,
    ).count() == 1
    # Move to B — old vote on A gone, new vote on B
    r2 = client.post(_vote_url(b.reference_number))
    assert r2.status_code == 302
    assert SuggestionVote.objects.filter(
        user_id=org_admin_user.id, suggestion_id=a.id,
    ).count() == 0
    assert SuggestionVote.objects.filter(
        user_id=org_admin_user.id, suggestion_id=b.id,
    ).count() == 1


def test_vote_toggle_second_click_removes_vote_even_on_non_open_status(
    client, org_admin_user, suggestion,
):
    """Tests the §7.1 reorder: toggle-off allowed on any status.

    Setup intentionally bypasses transition_suggestion (which would clear
    votes) by direct ORM mutation. This constructs the "stale browser tab"
    scenario the reorder is designed to handle.
    """
    client.force_login(org_admin_user)
    vote_on_suggestion(user_id=org_admin_user.id, suggestion_id=suggestion.id)
    # Direct ORM update: skip the repo's transition logic that would clear votes
    Suggestion.objects.filter(pk=suggestion.id).update(status="planning")
    # Now the user has a vote on a non-open suggestion — toggle-off should still work
    r = client.post(_vote_url(suggestion.reference_number))
    assert r.status_code == 302
    assert SuggestionVote.objects.filter(
        user_id=org_admin_user.id,
    ).count() == 0


def test_vote_toggle_non_open_status_raises_not_allowed_on_new_vote(
    org_admin_authenticated_client, shipped_suggestion,
):
    # Org admin has NO existing vote — creating a vote on a shipped suggestion
    # should fail (the view catches VoteNotAllowedError and redirects with msg)
    r = org_admin_authenticated_client.post(_vote_url(shipped_suggestion.reference_number))
    assert r.status_code == 302  # redirect, not crash
    # No vote was created
    assert SuggestionVote.objects.filter(
        suggestion_id=shipped_suggestion.id,
    ).count() == 0


# ─── Attachment download (3 tests) ────────────────────────────────────


def test_attachment_download_redirects_to_signed_url(
    staff_authenticated_client, suggestion, staff_user, monkeypatch,
):
    a = create_attachment(
        suggestion_id=suggestion.id,
        uploaded_by_id=staff_user.id,
        filename="test.png",
        content_type="image/png",
        supabase_key="suggestions/test.png",
        size_bytes=100,
    )

    # Mock get_storage_adapter to return an https URL (the local-test backend
    # returns file:// which Django rejects in HttpResponseRedirect).
    class _MockAdapter:
        def get_signed_url(self, key, *, expires_seconds=900):
            return f"https://example.test/signed/{key}"
    import tickets.views_suggestions as views_mod
    monkeypatch.setattr(views_mod, "get_storage_adapter", lambda: _MockAdapter())

    r = staff_authenticated_client.get(
        f"/tickets/suggestions/{suggestion.reference_number}/attachments/{a.id}/",
    )
    assert r.status_code == 302
    assert "example.test" in r.url


def test_attachment_download_end_user_403(
    authenticated_client, suggestion, staff_user,
):
    a = create_attachment(
        suggestion_id=suggestion.id,
        uploaded_by_id=staff_user.id,
        filename="test.png",
        content_type="image/png",
        supabase_key="suggestions/test.png",
        size_bytes=100,
    )
    r = authenticated_client.get(
        f"/tickets/suggestions/{suggestion.reference_number}/attachments/{a.id}/",
    )
    assert r.status_code == 403


def test_attachment_download_404_on_wrong_suggestion_or_soft_deleted(
    client, suggestion, org_admin_user, staff_user, monkeypatch,
):
    """Three defensive paths for the download view:

    1. Cross-suggestion scoping: attachment_id from suggestion A paired with
       ref of suggestion B → 404 even for staff (URL-tampering defense).
    2. Soft-deleted suggestion + non-staff viewer → 404 (mirrors detail view
       gate; a bookmarked URL cannot continue downloading deleted content).
    3. Same soft-deleted suggestion + staff viewer → still allowed
       (staff retain access for moderation).
    """
    from tickets.repos.suggestions_repo import soft_delete_suggestion

    other = create_suggestion(
        title="Other", body="", body_rendered="",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    other_attachment = create_attachment(
        suggestion_id=other.id,
        uploaded_by_id=staff_user.id,
        filename="other.png",
        content_type="image/png",
        supabase_key="suggestions/other.png",
        size_bytes=100,
    )

    # Path 1: staff with cross-suggestion id → 404
    client.force_login(staff_user)
    r1 = client.get(
        f"/tickets/suggestions/{suggestion.reference_number}/attachments/{other_attachment.id}/",
    )
    assert r1.status_code == 404

    # Path 2: soft-delete a suggestion that has its OWN attachment, then
    # non-staff requests the download → 404
    own_attachment = create_attachment(
        suggestion_id=suggestion.id,
        uploaded_by_id=staff_user.id,
        filename="own.png",
        content_type="image/png",
        supabase_key="suggestions/own.png",
        size_bytes=100,
    )
    soft_delete_suggestion(
        suggestion.id, actor_id=staff_user.id, actor_role="admin",
    )
    client.force_login(org_admin_user)
    r2 = client.get(
        f"/tickets/suggestions/{suggestion.reference_number}/attachments/{own_attachment.id}/",
    )
    assert r2.status_code == 404

    # Path 3: staff viewer on the soft-deleted suggestion → still allowed.
    # Mock the storage adapter to return an https URL (local backend's file://
    # would be rejected by HttpResponseRedirect).
    class _MockAdapter:
        def get_signed_url(self, key, *, expires_seconds=900):
            return f"https://example.test/signed/{key}"
    import tickets.views_suggestions as views_mod
    monkeypatch.setattr(views_mod, "get_storage_adapter", lambda: _MockAdapter())

    client.force_login(staff_user)
    r3 = client.get(
        f"/tickets/suggestions/{suggestion.reference_number}/attachments/{own_attachment.id}/",
    )
    assert r3.status_code == 302
    assert "example.test" in r3.url
