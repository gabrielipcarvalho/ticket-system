"""Phase 5 notification dispatch tests (suggestion board).

12 unit-level tests calling the dispatch functions directly + 3 integration
tests posting to the wired views and verifying the dispatch was invoked.
"""

from unittest.mock import MagicMock, patch

import pytest
from django.core import mail
from django.test import override_settings

from tickets import notification_dispatch
from tickets.repos.suggestion_comments_repo import create_comment
from tickets.repos.suggestion_votes_repo import vote_on_suggestion
from tickets.repos.suggestions_repo import get_suggestion_by_ref
from tickets.repos.users_repo import set_global_unsubscribe

pytestmark = pytest.mark.django_db


@pytest.fixture
def captured_adapter(monkeypatch):
    """Replace the notifications adapter factory with a mock that captures sends."""
    mock = MagicMock()
    monkeypatch.setattr(
        notification_dispatch,
        "get_notifications_adapter",
        lambda: mock,
    )
    return mock


# ─────────────────────────────────────────────────────────────
# Test 1-2: suggestion_posted (unit)
# ─────────────────────────────────────────────────────────────

def test_suggestion_posted_emails_staff_inbox(
    captured_adapter, suggestion, org_admin_user, settings,
):
    settings.STAFF_NOTIFICATION_EMAIL = "tickets@example.com"
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=org_admin_user.id,
    )
    notification_dispatch.send_suggestion_posted_notification(dto)

    assert captured_adapter.send.call_count == 1
    payload = captured_adapter.send.call_args[0][0]
    assert payload.event_type == "suggestion_posted"
    assert payload.recipients[0].email == "tickets@example.com"
    assert payload.ticket_reference.startswith("SG-")
    assert payload.ticket_title == suggestion.title


def test_suggestion_posted_does_not_email_when_STAFF_NOTIFICATION_EMAIL_empty(
    captured_adapter, suggestion, org_admin_user, settings,
):
    settings.STAFF_NOTIFICATION_EMAIL = ""
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=org_admin_user.id,
    )
    notification_dispatch.send_suggestion_posted_notification(dto)

    captured_adapter.send.assert_not_called()


# ─────────────────────────────────────────────────────────────
# Test 3-8: suggestion_status_changed (unit)
# ─────────────────────────────────────────────────────────────

def test_suggestion_status_change_emails_author(
    captured_adapter, suggestion, org_admin_user, staff_user,
):
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=staff_user.id,
    )
    notification_dispatch.send_suggestion_status_changed_notification(
        dto,
        old_status="open", new_status="planning",
        voter_user_ids=[],
        commenter_user_ids=[],
        actor_id=staff_user.id,
    )

    assert captured_adapter.send.call_count == 1
    payload = captured_adapter.send.call_args[0][0]
    emails = [r.email for r in payload.recipients]
    assert org_admin_user.email in emails


def test_suggestion_status_change_emails_previous_voters_from_metadata(
    captured_adapter, suggestion, staff_user, second_org_user,
):
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=staff_user.id,
    )
    notification_dispatch.send_suggestion_status_changed_notification(
        dto,
        old_status="open", new_status="planning",
        voter_user_ids=[second_org_user.id],
        commenter_user_ids=[],
        actor_id=staff_user.id,
    )
    payload = captured_adapter.send.call_args[0][0]
    emails = [r.email for r in payload.recipients]
    assert second_org_user.email in emails


def test_suggestion_status_change_emails_previous_commenters_from_metadata(
    captured_adapter, suggestion, staff_user, second_org_user,
):
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=staff_user.id,
    )
    notification_dispatch.send_suggestion_status_changed_notification(
        dto,
        old_status="open", new_status="planning",
        voter_user_ids=[],
        commenter_user_ids=[second_org_user.id],
        actor_id=staff_user.id,
    )
    payload = captured_adapter.send.call_args[0][0]
    emails = [r.email for r in payload.recipients]
    assert second_org_user.email in emails


def test_suggestion_status_change_deduplicates_recipients(
    captured_adapter, suggestion, staff_user, second_org_user,
):
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=staff_user.id,
    )
    notification_dispatch.send_suggestion_status_changed_notification(
        dto,
        old_status="open", new_status="planning",
        voter_user_ids=[second_org_user.id, second_org_user.id],
        commenter_user_ids=[second_org_user.id],
        actor_id=staff_user.id,
    )
    payload = captured_adapter.send.call_args[0][0]
    emails = [r.email for r in payload.recipients]
    assert emails.count(second_org_user.email) == 1


def test_suggestion_status_change_respects_global_unsubscribe(
    captured_adapter, suggestion, org_admin_user, staff_user, second_org_user,
):
    """Globally unsubscribed users are dropped; other recipients still receive.

    Dual-assertion (per L-R2-5 fix): verifies the unsubscribed user is NOT
    in the recipient list AND the author (org_admin_user, not unsubscribed)
    IS in the recipient list. Without the positive assertion, a bug that
    dropped ALL recipients would still pass.
    """
    set_global_unsubscribe(second_org_user.id, unsubscribed=True)

    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=staff_user.id,
    )
    notification_dispatch.send_suggestion_status_changed_notification(
        dto,
        old_status="open", new_status="planning",
        voter_user_ids=[second_org_user.id],
        commenter_user_ids=[],
        actor_id=staff_user.id,
    )
    assert captured_adapter.send.called, "Expected send to be called — author is not unsubscribed"
    payload = captured_adapter.send.call_args[0][0]
    emails = [r.email for r in payload.recipients]
    assert second_org_user.email not in emails
    assert org_admin_user.email in emails


def test_suggestion_status_change_does_not_email_actor(
    captured_adapter, suggestion, org_admin_user,
):
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=org_admin_user.id,
    )
    notification_dispatch.send_suggestion_status_changed_notification(
        dto,
        old_status="open", new_status="planning",
        voter_user_ids=[],
        commenter_user_ids=[],
        actor_id=org_admin_user.id,
    )
    captured_adapter.send.assert_not_called()


# ─────────────────────────────────────────────────────────────
# Test 9-12: suggestion_comment_added (unit)
# ─────────────────────────────────────────────────────────────

def test_suggestion_comment_emails_author(
    captured_adapter, suggestion, org_admin_user, staff_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="hello", body_rendered="<p>hello</p>",
    )
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=staff_user.id,
    )
    notification_dispatch.send_suggestion_comment_added_notification(
        c, dto,
        previous_commenter_ids=[],
        actor_id=staff_user.id,
    )
    payload = captured_adapter.send.call_args[0][0]
    emails = [r.email for r in payload.recipients]
    assert org_admin_user.email in emails


def test_suggestion_comment_emails_previous_commenters(
    captured_adapter, suggestion, staff_user, second_org_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="new", body_rendered="<p>new</p>",
    )
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=staff_user.id,
    )
    notification_dispatch.send_suggestion_comment_added_notification(
        c, dto,
        previous_commenter_ids=[second_org_user.id],
        actor_id=staff_user.id,
    )
    payload = captured_adapter.send.call_args[0][0]
    emails = [r.email for r in payload.recipients]
    assert second_org_user.email in emails


def test_suggestion_comment_does_not_email_self(
    captured_adapter, suggestion, org_admin_user, staff_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="self", body_rendered="",
    )
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=staff_user.id,
    )
    notification_dispatch.send_suggestion_comment_added_notification(
        c, dto,
        previous_commenter_ids=[staff_user.id],
        actor_id=staff_user.id,
    )
    # Author (org_admin_user) is a valid recipient so send MUST fire;
    # the actor (staff_user) must NOT appear in recipients.
    assert captured_adapter.send.called, "Expected send to be called — author is not the actor"
    payload = captured_adapter.send.call_args[0][0]
    emails = [r.email for r in payload.recipients]
    assert staff_user.email not in emails
    assert org_admin_user.email in emails


def test_suggestion_comment_respects_global_unsubscribe(
    captured_adapter, suggestion, org_admin_user, staff_user,
):
    set_global_unsubscribe(org_admin_user.id, unsubscribed=True)

    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="x", body_rendered="",
    )
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=staff_user.id,
    )
    notification_dispatch.send_suggestion_comment_added_notification(
        c, dto,
        previous_commenter_ids=[],
        actor_id=staff_user.id,
    )
    captured_adapter.send.assert_not_called()


def _comment_by(author, suggestion, viewer):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=author.id,
        body="Please prioritise this", body_rendered="<p>Please prioritise this</p>",
    )
    dto = get_suggestion_by_ref(
        suggestion.reference_number, viewer_role="admin", viewer_user_id=viewer.id,
    )
    return c, dto


def test_client_comment_is_anonymous_to_clients_but_named_to_staff(
    captured_adapter, suggestion, org_admin_user, second_org_admin_user, staff_user,
):
    c, dto = _comment_by(second_org_admin_user, suggestion, second_org_admin_user)
    notification_dispatch.send_suggestion_comment_added_notification(
        c, dto,
        previous_commenter_ids=[staff_user.id],
        actor_id=second_org_admin_user.id,
    )
    shown_to = {
        r.email: call.args[0].comment_author_name
        for call in captured_adapter.send.call_args_list
        for r in call.args[0].recipients
    }
    assert shown_to == {
        org_admin_user.email: "Client Admin",
        staff_user.email: "Second OrgAdmin",
    }


def test_staff_comment_is_named_to_everyone_in_one_send(
    captured_adapter, suggestion, org_admin_user, second_org_admin_user, staff_user,
):
    c, dto = _comment_by(staff_user, suggestion, staff_user)
    notification_dispatch.send_suggestion_comment_added_notification(
        c, dto,
        previous_commenter_ids=[second_org_admin_user.id],
        actor_id=staff_user.id,
    )
    assert captured_adapter.send.call_count == 1
    payload = captured_adapter.send.call_args[0][0]
    assert payload.comment_author_name == "Tech Support"
    assert {r.email for r in payload.recipients} == {org_admin_user.email, second_org_admin_user.email}


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST_PASSWORD="smtp-test-only",
)
def test_rendered_client_email_never_contains_commenter_identity(
    suggestion, org_admin_user, second_org_admin_user, staff_user,
):
    c, dto = _comment_by(second_org_admin_user, suggestion, second_org_admin_user)
    notification_dispatch.send_suggestion_comment_added_notification(
        c, dto,
        previous_commenter_ids=[staff_user.id],
        actor_id=second_org_admin_user.id,
    )
    by_recipient = {m.to[0]: m for m in mail.outbox}
    client_msg = by_recipient[org_admin_user.email]
    client_text = client_msg.subject + client_msg.body + client_msg.alternatives[0][0]
    assert "Client Admin" in client_msg.subject
    for secret in ("Second", "OrgAdmin", second_org_admin_user.email):
        assert secret not in client_text
    assert "Second OrgAdmin" in by_recipient[staff_user.email].subject


# ─────────────────────────────────────────────────────────────
# Test 13-15: view → dispatch integration wiring (H1 fix)
# ─────────────────────────────────────────────────────────────

def test_create_view_dispatches_posted_notification(
    org_admin_authenticated_client, settings,
):
    """POSTing to suggestion_create_view fires send_suggestion_posted_notification."""
    settings.STAFF_NOTIFICATION_EMAIL = "tickets@example.com"
    with patch(
        "tickets.views_suggestions.notification_dispatch.send_suggestion_posted_notification"
    ) as mock_send:
        r = org_admin_authenticated_client.post("/tickets/suggestions/new/", {
            "title": "Integration wiring check",
            "body": "Body text here",
        })
        assert r.status_code == 302
        mock_send.assert_called_once()
        dto_arg = mock_send.call_args[0][0]
        assert dto_arg.title == "Integration wiring check"


def test_transition_view_reads_event_metadata_and_dispatches(
    staff_authenticated_client, suggestion, staff_user, second_org_user,
):
    """Integration: transition view reads the freshly-written STATUS_CHANGED
    metadata and passes voter_user_ids + commenter_user_ids to the dispatch call.

    Highest-risk wiring path in Phase 5: the metadata snapshot is written
    inside transition_suggestion's atomic block and must survive the
    round-trip through list_events + reversed() + UUID().
    """
    vote_on_suggestion(user_id=second_org_user.id, suggestion_id=suggestion.id)
    create_comment(
        suggestion_id=suggestion.id,
        author_id=second_org_user.id,
        body="before transition", body_rendered="",
    )

    with patch(
        "tickets.views_suggestions.notification_dispatch.send_suggestion_status_changed_notification"
    ) as mock_send:
        r = staff_authenticated_client.post(
            f"/tickets/suggestions/{suggestion.reference_number}/transition/",
            {"new_status": "planning"},
        )
        assert r.status_code == 302
        mock_send.assert_called_once()
        kwargs = mock_send.call_args.kwargs
        assert kwargs["old_status"] == "open"
        assert kwargs["new_status"] == "planning"
        assert second_org_user.id in kwargs["voter_user_ids"]
        assert second_org_user.id in kwargs["commenter_user_ids"]
        assert kwargs["actor_id"] == staff_user.id


def test_comment_post_view_dispatches_comment_added_notification(
    client, suggestion, second_org_admin_user, org_admin_user,
):
    """POSTing to suggestion_comment_post_view fires send_suggestion_comment_added_notification.

    Uses a cross-org admin (second_org_admin_user) commenting on a suggestion
    authored by org_admin_user. This exercises the §D.3 staff-view re-fetch:
    the view's initial dto.author_id would be anonymized to None for this
    viewer (Phase 1 mapper anonymizes author identity for non-staff viewers),
    but staff_dto populated via viewer_role="admin" re-fetch has the real
    author_id so the dispatch function can add the author to the recipient set.
    """
    client.force_login(second_org_admin_user)
    with patch(
        "tickets.views_suggestions.notification_dispatch.send_suggestion_comment_added_notification"
    ) as mock_send:
        r = client.post(
            f"/tickets/suggestions/{suggestion.reference_number}/comment/",
            {"body": "Integration test comment"},
        )
        assert r.status_code == 302
        mock_send.assert_called_once()
        comment_arg = mock_send.call_args[0][0]
        staff_dto_arg = mock_send.call_args[0][1]
        assert comment_arg.body == "Integration test comment"
        assert staff_dto_arg.author_id == org_admin_user.id
        kwargs = mock_send.call_args.kwargs
        assert kwargs["actor_id"] == second_org_admin_user.id
