"""Integration tests for tickets.repos.suggestion_comments_repo."""

import pytest

from tickets.models import SuggestionComment, SuggestionCommentVersion, SuggestionEvent
from tickets.repos.suggestion_comments_repo import (
    count_comments,
    create_comment,
    edit_comment,
    get_comment,
    list_comments,
    soft_delete_comment,
)

pytestmark = pytest.mark.django_db


def test_create_comment_assigns_sequence_and_logs_event(suggestion, staff_user):
    c1 = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="first", body_rendered="",
    )
    c2 = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="second", body_rendered="",
    )
    assert c1.sequence_number == 1
    assert c2.sequence_number == 2
    # Event logged per comment
    events = SuggestionEvent.objects.filter(
        suggestion_id=suggestion.id, action="comment_added",
    )
    assert events.count() == 2


def test_edit_comment_creates_version_record_with_old_body_and_sets_is_edited_flag(
    suggestion, staff_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="old", body_rendered="<p>old</p>",
    )
    # is_edited starts False
    assert c.is_edited is False

    updated = edit_comment(
        c.id,
        new_body="new",
        new_body_rendered="<p>new</p>",
        editor_id=staff_user.id,
    )
    # Version snapshot has the OLD body
    version = SuggestionCommentVersion.objects.get(comment_id=c.id)
    assert version.body == "old"
    assert version.version_number == 1
    # Re-fetched DTO has is_edited=True (via _has_versions annotation)
    assert updated.is_edited is True
    assert updated.body == "new"


def test_soft_delete_comment_preserves_thread(suggestion, staff_user, org_admin_user):
    parent = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="parent", body_rendered="",
    )
    child = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="reply", body_rendered="",
        parent_id=parent.id,
    )
    soft_delete_comment(
        parent.id, deleter_id=staff_user.id, deleter_role="staff",
    )
    # Child's parent_id is unchanged
    child_row = SuggestionComment.objects.get(pk=child.id)
    assert child_row.parent_id == parent.id
    # Parent flagged
    parent_row = SuggestionComment.objects.get(pk=parent.id)
    assert parent_row.is_deleted is True


def test_list_and_count_comments_soft_delete_semantics(
    suggestion, staff_user, org_admin_user, second_org_admin_user,
):
    """Contract: count_comments excludes soft-deleted; list_comments INCLUDES them
    flagged, and the mapper structurally redacts body for NON-staff viewers.
    """
    c1 = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="active", body_rendered="<p>active</p>",
    )
    c2 = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="will-delete", body_rendered="<p>will-delete</p>",
    )
    soft_delete_comment(
        c2.id, deleter_id=staff_user.id, deleter_role="staff",
    )
    # count excludes c2
    assert count_comments(suggestion.id) == 1

    # Staff viewer: list includes c2 with is_deleted=True and ORIGINAL body
    staff_rows = list_comments(
        suggestion.id, viewer_role="staff", viewer_user_id=staff_user.id,
    )
    assert len(staff_rows) == 2
    staff_deleted = next(r for r in staff_rows if r.id == c2.id)
    assert staff_deleted.is_deleted is True
    assert staff_deleted.body == "will-delete"
    assert staff_deleted.body_rendered == "<p>will-delete</p>"

    # Non-staff viewer: list includes c2 with is_deleted=True but EMPTY body
    # (mapper-layer structural redaction)
    client_rows = list_comments(
        suggestion.id,
        viewer_role="end_user",
        viewer_user_id=second_org_admin_user.id,
    )
    assert len(client_rows) == 2
    client_deleted = next(r for r in client_rows if r.id == c2.id)
    assert client_deleted.is_deleted is True
    assert client_deleted.body == ""
    assert client_deleted.body_rendered == ""


def test_mapper_comment_anonymization_four_cases(
    suggestion, staff_user, org_admin_user, second_org_admin_user,
):
    """Parametrized test covering the 4 mapper branches.

    Cases:
      1. Staff viewer sees any comment's real author (staff and org_admin authors)
      2. Own comment: org_admin sees their own real name
      3. Operator-staff author: client viewer sees staff's real name
      4. Other client: client viewer sees "Client Admin"
    """
    # Staff comment
    staff_c = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="staff note", body_rendered="",
    )
    # Org admin (author of suggestion) comment
    oa_c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="org admin note", body_rendered="",
    )

    # Case 1: staff viewer sees real names on BOTH
    staff_view_staff = get_comment(
        staff_c.id, viewer_role="staff", viewer_user_id=staff_user.id,
    )
    staff_view_oa = get_comment(
        oa_c.id, viewer_role="staff", viewer_user_id=staff_user.id,
    )
    assert staff_view_staff.author_name == staff_user.full_name
    assert staff_view_oa.author_name == org_admin_user.full_name

    # Case 2: org_admin viewer sees their OWN comment's real name
    own_view = get_comment(
        oa_c.id, viewer_role="end_user", viewer_user_id=org_admin_user.id,
    )
    assert own_view.author_name == org_admin_user.full_name

    # Case 3: second_org_admin viewer (client) sees the STAFF comment's real name
    client_view_staff = get_comment(
        staff_c.id, viewer_role="end_user", viewer_user_id=second_org_admin_user.id,
    )
    assert client_view_staff.author_name == staff_user.full_name

    # Case 4: second_org_admin viewer (client) sees OTHER org_admin's comment ANONYMIZED
    client_view_oa = get_comment(
        oa_c.id, viewer_role="end_user", viewer_user_id=second_org_admin_user.id,
    )
    assert client_view_oa.author_name == "Client Admin"
    assert client_view_oa.author_id is None
    assert client_view_oa.author_organization_name == ""


def test_parent_threading_one_level(suggestion, staff_user, org_admin_user):
    parent = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="p", body_rendered="",
    )
    child = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="c", body_rendered="",
        parent_id=parent.id,
    )
    assert child.parent_id == parent.id
