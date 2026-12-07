"""Cross-org anonymity tests for suggestion comments (Phase 4)."""

import pytest

from accounts.models import User
from tickets.repos.suggestion_comments_repo import create_comment, get_comment
from tickets.types.repo_dto import SuggestionCommentDetail

pytestmark = pytest.mark.django_db


def _detail_url(ref): return f"/tickets/suggestions/{ref}/"


def test_staff_sees_all_comment_authors_with_names_and_emails(
    staff_authenticated_client, suggestion, org_admin_user, second_org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="my note", body_rendered="<p>my note</p>",
    )
    # Staff direct repo fetch
    dto = get_comment(c.id, viewer_role="staff", viewer_user_id=second_org_admin_user.id)
    assert dto.author_name == org_admin_user.full_name
    assert dto.author_email == org_admin_user.email


def test_org_admin_sees_own_comment_with_own_name(
    suggestion, org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="mine", body_rendered="",
    )
    dto = get_comment(
        c.id, viewer_role="end_user", viewer_user_id=org_admin_user.id,
    )
    assert dto.author_name == org_admin_user.full_name


def test_org_admin_sees_other_org_admin_comment_as_client_admin(
    suggestion, org_admin_user, second_org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=second_org_admin_user.id,
        body="theirs", body_rendered="",
    )
    dto = get_comment(
        c.id, viewer_role="end_user", viewer_user_id=org_admin_user.id,
    )
    assert dto.author_name == "Client Admin"
    assert dto.author_id is None
    assert dto.author_email == ""
    assert dto.author_organization_name == ""


def test_org_admin_sees_operator_comment_with_real_name(
    suggestion, staff_user, org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="operator speaks", body_rendered="",
    )
    dto = get_comment(
        c.id, viewer_role="end_user", viewer_user_id=org_admin_user.id,
    )
    assert dto.author_name == staff_user.full_name


def test_org_admin_does_not_see_author_email_for_non_own(
    suggestion, org_admin_user, second_org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=second_org_admin_user.id,
        body="hidden", body_rendered="",
    )
    dto = get_comment(
        c.id, viewer_role="end_user", viewer_user_id=org_admin_user.id,
    )
    assert dto.author_email == ""
    assert second_org_admin_user.email != dto.author_email


def test_org_admin_does_not_see_author_organization_for_non_own(
    suggestion, org_admin_user, second_org_admin_user, second_org,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=second_org_admin_user.id,
        body="hidden org", body_rendered="",
    )
    dto = get_comment(
        c.id, viewer_role="end_user", viewer_user_id=org_admin_user.id,
    )
    assert dto.author_organization_name == ""
    assert dto.author_organization_id is None
    assert second_org.name != dto.author_organization_name


def test_deleted_user_renders_as_deleted_user(
    suggestion, staff_user, org_admin_user,
):
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="orphan", body_rendered="",
    )
    # Set author to NULL via direct ORM (simulates user cascade SET_NULL)
    from tickets.models import SuggestionComment
    SuggestionComment.objects.filter(pk=c.id).update(author_id=None)
    dto = get_comment(
        c.id, viewer_role="staff", viewer_user_id=staff_user.id,
    )
    assert dto.author_name == "Deleted User"
    assert dto.author_id is None


def test_anonymized_author_id_is_None_in_dto(
    suggestion, org_admin_user, second_org_admin_user,
):
    """Structural test: scrubbed DTO has author_id=None for non-own non-staff cases."""
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=second_org_admin_user.id,
        body="b", body_rendered="",
    )
    dto = get_comment(
        c.id, viewer_role="end_user", viewer_user_id=org_admin_user.id,
    )
    assert isinstance(dto, SuggestionCommentDetail)
    assert dto.author_id is None


def test_viewer_user_id_none_forces_anonymization_for_non_staff(
    suggestion, org_admin_user,
):
    """viewer_user_id=None with non-staff viewer_role degenerates to full anonymization.

    The `is_own_comment` mapper branch short-circuits to False when
    viewer_user_id is None, so no comment can be "matched" against the viewer
    as their own. Combined with a non-staff viewer_role and a non-operator
    author, this forces the anonymized ("Client Admin") branch. Locks in the
    behavior so a future code path passing viewer_user_id=None (e.g. an
    anonymous read endpoint) cannot accidentally reveal real author data.
    """
    c = create_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="content", body_rendered="<p>content</p>",
    )
    dto = get_comment(
        c.id, viewer_role="end_user", viewer_user_id=None,
    )
    assert dto.author_name == "Client Admin"
    assert dto.author_id is None
    assert dto.author_email == ""
    assert dto.author_organization_name == ""
    assert dto.author_organization_id is None
