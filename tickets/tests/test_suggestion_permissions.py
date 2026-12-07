"""Pure unit tests for tickets.services.suggestion_permissions.

Zero DB. Zero Django. Exercises the permission helpers with controlled inputs.
"""

from uuid import uuid4

import pytest

from tickets.services.suggestion_permissions import (
    can_comment_on_suggestion,
    can_create_suggestion,
    can_delete_suggestion,
    can_edit_comment,
    can_edit_suggestion,
    can_transition_suggestion,
    can_view_suggestion_board,
    can_vote_on_suggestion,
    comment_author_display_name,
    compute_timeline_side,
)


ORG_ID = uuid4()
USER_A = uuid4()
USER_B = uuid4()


# ─── View board (5 tests) ─────────────────────────────────────────────


def test_staff_can_view_board():
    assert can_view_suggestion_board(
        user_role="staff", is_org_admin=False, organization_id=None,
    ) is True


def test_admin_can_view_board():
    assert can_view_suggestion_board(
        user_role="admin", is_org_admin=False, organization_id=None,
    ) is True


def test_org_admin_can_view_board():
    assert can_view_suggestion_board(
        user_role="end_user", is_org_admin=True, organization_id=ORG_ID,
    ) is True


def test_end_user_cannot_view_board():
    assert can_view_suggestion_board(
        user_role="end_user", is_org_admin=False, organization_id=ORG_ID,
    ) is False


def test_orphan_org_admin_cannot_view_board():
    # is_org_admin=True with organization_id=None is defensively denied
    assert can_view_suggestion_board(
        user_role="end_user", is_org_admin=True, organization_id=None,
    ) is False


# ─── Create (3 tests) ─────────────────────────────────────────────────


def test_staff_can_create():
    assert can_create_suggestion(
        user_role="staff", is_org_admin=False, organization_id=None,
    ) is True


def test_org_admin_can_create():
    assert can_create_suggestion(
        user_role="end_user", is_org_admin=True, organization_id=ORG_ID,
    ) is True


def test_end_user_cannot_create():
    assert can_create_suggestion(
        user_role="end_user", is_org_admin=False, organization_id=ORG_ID,
    ) is False


# ─── Edit suggestion (5 tests) ────────────────────────────────────────


def test_staff_can_edit_any_suggestion():
    # Staff can edit regardless of status or comments
    assert can_edit_suggestion(
        editor_role="staff",
        editor_id=USER_B,  # not the author
        author_id=USER_A,
        suggestion_status="shipped",  # terminal
        has_comments=True,
    ) is True


def test_org_admin_can_edit_own_open_no_comments():
    assert can_edit_suggestion(
        editor_role="end_user",
        editor_id=USER_A,
        author_id=USER_A,
        suggestion_status="open",
        has_comments=False,
    ) is True


def test_org_admin_cannot_edit_own_after_comment():
    assert can_edit_suggestion(
        editor_role="end_user",
        editor_id=USER_A,
        author_id=USER_A,
        suggestion_status="open",
        has_comments=True,
    ) is False


def test_org_admin_cannot_edit_own_after_status_change():
    assert can_edit_suggestion(
        editor_role="end_user",
        editor_id=USER_A,
        author_id=USER_A,
        suggestion_status="planning",
        has_comments=False,
    ) is False


def test_org_admin_cannot_edit_others():
    assert can_edit_suggestion(
        editor_role="end_user",
        editor_id=USER_A,
        author_id=USER_B,
        suggestion_status="open",
        has_comments=False,
    ) is False


# ─── Delete suggestion (1 parametrized-in-spirit test) ────────────────


def test_delete_mirrors_edit_rules():
    # Same inputs should produce same outputs as can_edit_suggestion
    cases = [
        # (role, editor, author, status, has_comments, expected)
        ("staff", USER_B, USER_A, "shipped", True, True),
        ("end_user", USER_A, USER_A, "open", False, True),
        ("end_user", USER_A, USER_A, "open", True, False),
        ("end_user", USER_A, USER_A, "planning", False, False),
        ("end_user", USER_A, USER_B, "open", False, False),
    ]
    for role, eid, aid, status, has_c, expected in cases:
        edit = can_edit_suggestion(
            editor_role=role, editor_id=eid, author_id=aid,
            suggestion_status=status, has_comments=has_c,
        )
        delete = can_delete_suggestion(
            deleter_role=role, deleter_id=eid, author_id=aid,
            suggestion_status=status, has_comments=has_c,
        )
        assert edit == delete == expected, (
            f"Mismatch for {role}/{eid}/{aid}/{status}/{has_c}: "
            f"edit={edit} delete={delete} expected={expected}"
        )


# ─── Transition (3 tests) ─────────────────────────────────────────────


def test_staff_can_transition():
    assert can_transition_suggestion(actor_role="staff") is True
    assert can_transition_suggestion(actor_role="admin") is True


def test_org_admin_cannot_transition():
    # is_org_admin is irrelevant — only role matters
    assert can_transition_suggestion(actor_role="end_user") is False


def test_end_user_cannot_transition():
    assert can_transition_suggestion(actor_role="end_user") is False


# ─── Vote (3 tests) ───────────────────────────────────────────────────


def test_can_vote_only_on_open_status():
    for status in ("planning", "in_progress", "shipped", "declined"):
        assert can_vote_on_suggestion(
            user_role="end_user",
            is_org_admin=True,
            organization_id=ORG_ID,
            suggestion_status=status,
        ) is False
    assert can_vote_on_suggestion(
        user_role="end_user",
        is_org_admin=True,
        organization_id=ORG_ID,
        suggestion_status="open",
    ) is True


def test_staff_can_vote_on_open():
    assert can_vote_on_suggestion(
        user_role="staff",
        is_org_admin=False,
        organization_id=None,
        suggestion_status="open",
    ) is True


def test_end_user_cannot_vote():
    assert can_vote_on_suggestion(
        user_role="end_user",
        is_org_admin=False,
        organization_id=ORG_ID,
        suggestion_status="open",
    ) is False


# ─── Comment (3 tests) ────────────────────────────────────────────────


def test_staff_can_comment():
    assert can_comment_on_suggestion(
        user_role="staff", is_org_admin=False, organization_id=None,
    ) is True


def test_org_admin_can_comment():
    assert can_comment_on_suggestion(
        user_role="end_user", is_org_admin=True, organization_id=ORG_ID,
    ) is True


def test_end_user_cannot_comment():
    assert can_comment_on_suggestion(
        user_role="end_user", is_org_admin=False, organization_id=ORG_ID,
    ) is False


# ─── Edit/delete comment (2 tests) ────────────────────────────────────


def test_can_edit_own_comment():
    assert can_edit_comment(
        editor_role="end_user", editor_id=USER_A, author_id=USER_A,
    ) is True
    assert can_edit_comment(
        editor_role="end_user", editor_id=USER_A, author_id=USER_B,
    ) is False


def test_staff_can_edit_any_comment():
    assert can_edit_comment(
        editor_role="staff", editor_id=USER_B, author_id=USER_A,
    ) is True


# ─── Timeline side (3 tests) ──────────────────────────────────────────


def test_timeline_side_left_for_staff():
    assert compute_timeline_side("staff") == "left"


def test_timeline_side_left_for_admin():
    assert compute_timeline_side("admin") == "left"


def test_timeline_side_right_for_org_admin():
    assert compute_timeline_side("end_user") == "right"


@pytest.mark.parametrize(
    ("author_role", "viewer_role", "expected"),
    [
        ("end_user", "end_user", "Client Admin"),
        ("end_user", "staff", "Jo Client"),
        ("end_user", "admin", "Jo Client"),
        ("staff", "end_user", "Jo Client"),
        ("admin", "end_user", "Jo Client"),
    ],
)
def test_comment_author_display_name(author_role, viewer_role, expected):
    assert comment_author_display_name(
        author_name="Jo Client", author_role=author_role, viewer_role=viewer_role,
    ) == expected
