"""
Pure service: permission checks for suggestion actions.

Zero Django imports.
"""

from uuid import UUID

STAFF_ROLES_SET = frozenset({"staff", "admin"})

ANONYMOUS_CLIENT_AUTHOR = "Client Admin"


def comment_author_display_name(*, author_name: str, author_role: str, viewer_role: str) -> str:
    """The comment author's name as `viewer_role` may see it: client authors stay anonymous to clients."""
    if viewer_role in STAFF_ROLES_SET or author_role in STAFF_ROLES_SET:
        return author_name
    return ANONYMOUS_CLIENT_AUTHOR


def can_view_suggestion_board(
    *, user_role: str, is_org_admin: bool, organization_id: UUID | None,
) -> bool:
    if user_role in STAFF_ROLES_SET:
        return True
    if is_org_admin and organization_id is not None:
        return True
    return False


def can_create_suggestion(
    *, user_role: str, is_org_admin: bool, organization_id: UUID | None,
) -> bool:
    return can_view_suggestion_board(
        user_role=user_role,
        is_org_admin=is_org_admin,
        organization_id=organization_id,
    )


def can_edit_suggestion(
    *,
    editor_role: str,
    editor_id: UUID,
    author_id: UUID,
    suggestion_status: str,
    has_comments: bool,
) -> bool:
    if editor_role in STAFF_ROLES_SET:
        return True
    if editor_id == author_id and suggestion_status == "open" and not has_comments:
        return True
    return False


def can_delete_suggestion(
    *,
    deleter_role: str,
    deleter_id: UUID,
    author_id: UUID,
    suggestion_status: str,
    has_comments: bool,
) -> bool:
    return can_edit_suggestion(
        editor_role=deleter_role,
        editor_id=deleter_id,
        author_id=author_id,
        suggestion_status=suggestion_status,
        has_comments=has_comments,
    )


def can_transition_suggestion(*, actor_role: str) -> bool:
    return actor_role in STAFF_ROLES_SET


def can_vote_on_suggestion(
    *,
    user_role: str,
    is_org_admin: bool,
    organization_id: UUID | None,
    suggestion_status: str,
) -> bool:
    if user_role in STAFF_ROLES_SET:
        return suggestion_status == "open"
    if is_org_admin and organization_id is not None:
        return suggestion_status == "open"
    return False


def can_comment_on_suggestion(
    *, user_role: str, is_org_admin: bool, organization_id: UUID | None,
) -> bool:
    if user_role in STAFF_ROLES_SET:
        return True
    if is_org_admin and organization_id is not None:
        return True
    return False


def can_edit_comment(
    *, editor_role: str, editor_id: UUID, author_id: UUID,
) -> bool:
    if editor_role in STAFF_ROLES_SET:
        return True
    return editor_id == author_id


def can_delete_comment(
    *, deleter_role: str, deleter_id: UUID, author_id: UUID,
) -> bool:
    if deleter_role in STAFF_ROLES_SET:
        return True
    return deleter_id == author_id


def compute_timeline_side(author_role: str) -> str:
    """Return 'left' for operator staff/admin, 'right' for everyone else."""
    return "left" if author_role in STAFF_ROLES_SET else "right"
