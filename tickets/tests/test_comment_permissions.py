"""
Pure unit tests for tickets/services/comment_permissions.py

No DB access required — tests pure functions only.
"""

import uuid

import pytest

from tickets.services.comment_permissions import (
    can_delete_comment,
    can_edit_comment,
    can_edit_description,
    get_deleted_comment_visibility,
)


# ── Helpers ──────────────────────────────────────────────────────────

def _uid():
    return uuid.uuid4()


ORG_A = _uid()
ORG_B = _uid()
USER_A = _uid()
USER_B = _uid()


# ── can_edit_comment ─────────────────────────────────────────────────


class TestCanEditComment:
    """Tests for can_edit_comment."""

    def test_own_comment_always_editable(self):
        assert can_edit_comment(
            editor_role="end_user",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_A,
            comment_author_org_id=ORG_A,
            comment_type="public",
            is_deleted=False,
        )

    def test_deleted_comment_not_editable(self):
        assert not can_edit_comment(
            editor_role="admin",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_A,
            comment_author_org_id=ORG_A,
            comment_type="public",
            is_deleted=True,
        )

    def test_admin_cannot_edit_others_comment(self):
        assert not can_edit_comment(
            editor_role="admin",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_B,
            comment_type="internal",
            is_deleted=False,
        )

    def test_staff_cannot_edit_others_public(self):
        assert not can_edit_comment(
            editor_role="staff",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_B,
            comment_type="public",
            is_deleted=False,
        )

    def test_staff_cannot_edit_others_on_behalf(self):
        assert not can_edit_comment(
            editor_role="staff",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_B,
            comment_type="on_behalf",
            is_deleted=False,
        )

    def test_staff_cannot_edit_others_resolution(self):
        assert not can_edit_comment(
            editor_role="staff",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_B,
            comment_type="resolution",
            is_deleted=False,
        )

    def test_staff_cannot_edit_internal_by_other_staff(self):
        assert not can_edit_comment(
            editor_role="staff",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_A,
            comment_type="internal",
            is_deleted=False,
        )

    def test_org_admin_cannot_edit_same_org_employee(self):
        assert not can_edit_comment(
            editor_role="end_user",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=True,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_A,
            comment_type="public",
            is_deleted=False,
        )

    def test_org_admin_cannot_edit_different_org(self):
        assert not can_edit_comment(
            editor_role="end_user",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=True,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_B,
            comment_type="public",
            is_deleted=False,
        )

    def test_end_user_cannot_edit_others_comment(self):
        assert not can_edit_comment(
            editor_role="end_user",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_A,
            comment_type="public",
            is_deleted=False,
        )


# ── can_delete_comment ───────────────────────────────────────────────


class TestCanDeleteComment:
    """Tests for can_delete_comment."""

    def test_admin_hard_delete(self):
        allowed, dtype = can_delete_comment(
            editor_role="admin",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_B,
            comment_type="public",
            is_deleted=False,
        )
        assert allowed is True
        assert dtype == "hard"

    def test_own_comment_soft_delete(self):
        allowed, dtype = can_delete_comment(
            editor_role="end_user",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_A,
            comment_author_org_id=ORG_A,
            comment_type="public",
            is_deleted=False,
        )
        assert allowed is True
        assert dtype == "soft"

    def test_staff_cannot_delete_others_public(self):
        allowed, dtype = can_delete_comment(
            editor_role="staff",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_B,
            comment_type="public",
            is_deleted=False,
        )
        assert allowed is False

    def test_staff_cannot_delete_internal_by_other(self):
        allowed, dtype = can_delete_comment(
            editor_role="staff",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_A,
            comment_type="internal",
            is_deleted=False,
        )
        assert allowed is False

    def test_already_deleted_blocked(self):
        allowed, dtype = can_delete_comment(
            editor_role="admin",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_B,
            comment_type="public",
            is_deleted=True,
        )
        assert allowed is False

    def test_end_user_cannot_delete_others(self):
        allowed, dtype = can_delete_comment(
            editor_role="end_user",
            editor_id=USER_A,
            editor_org_id=ORG_A,
            is_editor_org_admin=False,
            comment_author_id=USER_B,
            comment_author_org_id=ORG_A,
            comment_type="public",
            is_deleted=False,
        )
        assert allowed is False


# ── get_deleted_comment_visibility ───────────────────────────────────


class TestDeletedCommentVisibility:
    """Parameterized tests for the 4x4 deletion hierarchy matrix."""

    @pytest.mark.parametrize(
        "deleter_role,viewer_role,is_viewer_org_admin,expected",
        [
            # End user deletes
            ("end_user", "end_user", False, "hidden"),
            ("end_user", "end_user", True, "greyed"),
            ("end_user", "staff", False, "greyed_with_content"),
            ("end_user", "admin", False, "greyed_with_content"),
            # Org admin deletes
            ("org_admin", "end_user", False, "hidden"),
            ("org_admin", "end_user", True, "hidden"),
            ("org_admin", "staff", False, "hidden"),
            ("org_admin", "admin", False, "greyed_with_content"),
            # Staff deletes
            ("staff", "end_user", False, "hidden"),
            ("staff", "end_user", True, "hidden"),
            ("staff", "staff", False, "hidden"),
            ("staff", "admin", False, "greyed_with_content"),
            # Admin deletes (hard delete — gone for everyone)
            ("admin", "end_user", False, "gone"),
            ("admin", "end_user", True, "gone"),
            ("admin", "staff", False, "gone"),
            ("admin", "admin", False, "gone"),
        ],
    )
    def test_visibility_matrix(self, deleter_role, viewer_role, is_viewer_org_admin, expected):
        result = get_deleted_comment_visibility(
            deleter_role=deleter_role,
            viewer_role=viewer_role,
            is_viewer_org_admin=is_viewer_org_admin,
        )
        assert result == expected


# ── can_edit_description ─────────────────────────────────────────────


class TestCanEditDescription:
    """Tests for can_edit_description."""

    def test_requester_can_edit(self):
        assert can_edit_description(
            editor_role="end_user",
            editor_id=USER_A,
            requester_id=USER_A,
        )

    def test_staff_can_edit(self):
        assert can_edit_description(
            editor_role="staff",
            editor_id=USER_A,
            requester_id=USER_B,
        )

    def test_admin_can_edit(self):
        assert can_edit_description(
            editor_role="admin",
            editor_id=USER_A,
            requester_id=USER_B,
        )

    def test_other_end_user_cannot_edit(self):
        assert not can_edit_description(
            editor_role="end_user",
            editor_id=USER_A,
            requester_id=USER_B,
        )
