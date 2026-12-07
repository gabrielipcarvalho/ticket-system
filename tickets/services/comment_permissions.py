"""
Pure permission logic for comment editing and deletion.

ZERO Django imports. Uses only constants and primitive types.
"""

from __future__ import annotations

from uuid import UUID


def can_edit_comment(
    *,
    editor_role: str,
    editor_id: UUID,
    editor_org_id: UUID | None,
    is_editor_org_admin: bool,
    comment_author_id: UUID | None,
    comment_author_org_id: UUID | None,
    comment_type: str,
    is_deleted: bool,
) -> bool:
    """
    Determine whether an editor can edit a comment.

    Rules:
    - Cannot edit deleted comments.
    - Only the comment author can edit their own comment.
    """
    if is_deleted:
        return False

    # Only the author can edit their own comment
    if comment_author_id is not None and editor_id == comment_author_id:
        return True

    return False


def can_delete_comment(
    *,
    editor_role: str,
    editor_id: UUID,
    editor_org_id: UUID | None,
    is_editor_org_admin: bool,
    comment_author_id: UUID | None,
    comment_author_org_id: UUID | None,
    comment_type: str,
    is_deleted: bool,
) -> tuple[bool, str]:
    """
    Determine whether an editor can delete a comment, and the deletion type.

    Returns (allowed, delete_type) where delete_type is "soft" or "hard".
    Admin gets hard delete, comment author gets soft delete.
    Only portal admins and the comment's own author can delete.
    """
    if is_deleted:
        return False, ""

    # Admin — hard delete
    if editor_role == "admin":
        return True, "hard"

    # Own comment — soft delete
    if comment_author_id is not None and editor_id == comment_author_id:
        return True, "soft"

    return False, ""


def get_deleted_comment_visibility(
    *,
    deleter_role: str,
    viewer_role: str,
    is_viewer_org_admin: bool,
) -> str:
    """
    Determine how a deleted comment should appear to a viewer.

    Implements the 4x4 deletion hierarchy matrix:

    | Deleter    | Clients see | Org admins see  | Staff see        | Admins see       |
    |------------|-------------|-----------------|------------------|------------------|
    | end_user   | hidden      | greyed          | greyed_with_content | greyed_with_content |
    | org_admin  | hidden      | hidden          | hidden           | greyed_with_content |
    | staff      | hidden      | hidden          | hidden           | greyed_with_content |
    | admin      | gone        | gone            | gone             | gone             |

    Returns: "hidden", "greyed", "greyed_with_content", or "gone"

    Note: "gone" should never reach this function in practice because
    admin hard-deletes remove the row from the DB entirely.
    """
    # Admin hard-delete: gone for everyone
    if deleter_role == "admin":
        return "gone"

    # Determine viewer category
    if viewer_role == "admin":
        # Admins see greyed_with_content for all soft-deletes
        return "greyed_with_content"

    if deleter_role == "end_user":
        if viewer_role == "staff":
            return "greyed_with_content"
        if is_viewer_org_admin:
            return "greyed"
        # Regular end_user viewer
        return "hidden"

    # Deleter is org_admin or staff — hidden for everyone except admin
    # (admin case handled above)
    return "hidden"


def can_edit_description(
    *,
    editor_role: str,
    editor_id: UUID,
    requester_id: UUID,
) -> bool:
    """
    Determine whether an editor can edit a ticket description.

    Rules:
    - Requester can edit their own description.
    - Staff and admin can edit any description.
    """
    if editor_id == requester_id:
        return True
    if editor_role in ("staff", "admin"):
        return True
    return False
