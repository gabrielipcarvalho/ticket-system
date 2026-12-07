"""
Suggestion Board views — thin imperative shell.

Handles the board list page, hide toggle, detail, create/edit, delete,
status transitions, vote toggle, and attachment downloads. Comments come
in Phase 4; notifications come in Phase 5.
"""

from __future__ import annotations

import logging
from datetime import datetime
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import (
    Http404,
    HttpResponseForbidden,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django_ratelimit.decorators import ratelimit

from accounts.constants.roles import STAFF_ROLES
from tickets import notification_dispatch
from tickets.adapters.storage import StorageError, get_storage_adapter
from tickets.constants.suggestion_events import SuggestionEventAction
from tickets.repos import (
    suggestion_attachments_repo,
    suggestion_comment_attachments_repo,
    suggestion_comments_repo,
    suggestion_events_repo,
    suggestion_votes_repo,
    suggestions_repo,
)
from tickets.repos.errors import NotFoundError, StaleUpdateError
from tickets.repos.suggestion_votes_repo import VoteNotAllowedError
from tickets.services.comment_rendering import render_markdown
from tickets.services.suggestion_permissions import (
    can_comment_on_suggestion,
    can_create_suggestion,
    can_delete_comment,
    can_edit_comment,
    can_transition_suggestion,
    can_view_suggestion_board,
    compute_timeline_side,
)
from tickets.services.suggestion_transitions import (
    InvalidSuggestionTransitionError,
    validate_transition,
)

# Rename of _check_magic_bytes per spec §4.7 — the helper is now public
# in tickets/views.py and shared between ticket intake and suggestion create
from tickets.views import check_magic_bytes

logger = logging.getLogger(__name__)


MAX_TITLE_LEN = 300
MAX_BODY_LEN = 50_000
MAX_COMMENT_BODY_LEN = 50_000


ALLOWED_SUGGESTION_ORDERINGS = frozenset({
    "reference_number", "-reference_number",
    "title", "-title",
    "status", "-status",
    "vote_count", "-vote_count",
    "comment_count", "-comment_count",
    "created_at", "-created_at",
    "updated_at", "-updated_at",
})

DEFAULT_SUGGESTION_ORDERING = "-vote_count"

ALLOWED_STATUS_FILTERS = frozenset({
    "", "open", "planning", "in_progress", "shipped", "declined",
})

PAGE_SIZE = 25


@login_required
@ratelimit(key="user", rate="60/m", method="GET", block=True)
@require_GET
def suggestion_board_view(request):
    """Staff + org_admin board view. Table with filters, sorting, pagination."""
    user = request.user
    if not can_view_suggestion_board(
        user_role=user.role,
        is_org_admin=user.is_org_admin,
        organization_id=user.organization_id,
    ):
        return HttpResponseForbidden("Suggestion board access denied.")

    search = (request.GET.get("q") or "").strip()[:200]
    status = request.GET.get("status") or ""
    if status not in ALLOWED_STATUS_FILTERS:
        status = ""
    ordering = request.GET.get("ordering") or DEFAULT_SUGGESTION_ORDERING
    if ordering not in ALLOWED_SUGGESTION_ORDERINGS:
        ordering = DEFAULT_SUGGESTION_ORDERING
    try:
        page = max(1, int(request.GET.get("page") or "1"))
    except (TypeError, ValueError):
        page = 1
    offset = (page - 1) * PAGE_SIZE

    hide_shipped = bool(user.hide_shipped)
    hide_declined = bool(user.hide_declined)

    list_kwargs = {
        "viewer_role": user.role,
        "viewer_user_id": user.id,
        "search": search or None,
        "status": status or None,
        "hide_shipped": hide_shipped,
        "hide_declined": hide_declined,
    }
    suggestions = suggestions_repo.list_suggestions(
        **list_kwargs,
        ordering=ordering,
        limit=PAGE_SIZE,
        offset=offset,
    )
    total_count = suggestions_repo.count_suggestions(**list_kwargs)
    my_vote_suggestion = suggestions_repo.get_user_current_vote_suggestion(user.id)

    total_pages = max(1, (total_count + PAGE_SIZE - 1) // PAGE_SIZE)

    context = {
        "suggestions": suggestions,
        "total_count": total_count,
        "page": page,
        "total_pages": total_pages,
        "page_size": PAGE_SIZE,
        "search": search,
        "status_filter": status,
        "ordering": ordering,
        "hide_shipped": hide_shipped,
        "hide_declined": hide_declined,
        "my_vote_suggestion": my_vote_suggestion,
        "is_staff_role": user.role in STAFF_ROLES,
    }
    return render(request, "tickets/suggestion_board.html", context)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_POST
def suggestion_hide_toggle_view(request):
    """Persist user.hide_shipped / user.hide_declined preferences.

    Mirror of toggle_hide_status_view for suggestion filters. Accepts POST
    with field=hide_shipped or field=hide_declined and toggles the boolean.
    """
    user = request.user
    if not can_view_suggestion_board(
        user_role=user.role,
        is_org_admin=user.is_org_admin,
        organization_id=user.organization_id,
    ):
        return HttpResponseForbidden("Suggestion board access denied.")

    field = request.POST.get("field", "")
    if field not in {"hide_shipped", "hide_declined"}:
        return JsonResponse({"ok": False, "error": "invalid_field"}, status=400)

    new_value = not getattr(user, field)
    setattr(user, field, new_value)
    user.save(update_fields=[field, "updated_at"])
    logger.info("User %s toggled %s -> %s", user.id, field, new_value)
    return JsonResponse({"ok": True, "field": field, "value": new_value})


@login_required
@ratelimit(key="user", rate="60/m", method="GET", block=True)
@require_GET
def suggestion_detail_view(request, ref):
    """Full detail page with voting, edit/delete/transition controls."""
    user = request.user
    if not can_view_suggestion_board(
        user_role=user.role,
        is_org_admin=user.is_org_admin,
        organization_id=user.organization_id,
    ):
        return HttpResponseForbidden("Suggestion board access denied.")

    try:
        dto = suggestions_repo.get_suggestion_by_ref(
            ref,
            viewer_role=user.role,
            viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Suggestion not found") from exc

    is_staff_viewer = user.role in STAFF_ROLES

    if dto.is_deleted and not is_staff_viewer:
        raise Http404("Suggestion not found")

    events = []
    if is_staff_viewer:
        events = suggestion_events_repo.list_events(dto.id)

    attachments = suggestion_attachments_repo.list_attachments(dto.id)

    # Phase 4: fetch comments + their attachments + viewer permissions
    comments = suggestion_comments_repo.list_comments(
        dto.id, viewer_role=user.role, viewer_user_id=user.id,
    )
    attachment_comment_ids = [
        c.id for c in comments if is_staff_viewer or not c.is_deleted
    ]
    comment_attachments_map = (
        suggestion_comment_attachments_repo.list_attachments_for_comments(
            attachment_comment_ids,
        )
    )
    comments_with_attachments = [
        (c, comment_attachments_map.get(c.id, []))
        for c in comments
    ]

    can_comment = can_comment_on_suggestion(
        user_role=user.role,
        is_org_admin=user.is_org_admin,
        organization_id=user.organization_id,
    )

    context = {
        "suggestion": dto,
        "events": events,
        "attachments": attachments,
        "comments": comments,
        "comments_with_attachments": comments_with_attachments,
        "can_comment": can_comment,
        "current_user_id": user.id,
        "is_staff_role": is_staff_viewer,
    }
    return render(request, "tickets/suggestion_detail.html", context)


@login_required
@ratelimit(key="user", rate="10/m", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def suggestion_create_view(request):
    """Create a new suggestion (with optional attachments)."""
    user = request.user
    if not can_create_suggestion(
        user_role=user.role,
        is_org_admin=user.is_org_admin,
        organization_id=user.organization_id,
    ):
        return HttpResponseForbidden("Cannot create suggestions.")

    if request.method == "GET":
        return render(request, "tickets/suggestion_form.html", {
            "mode": "create",
            "suggestion": None,
            "form_errors": {},
            "form_values": {"title": "", "body": ""},
        })

    title = (request.POST.get("title") or "").strip()
    body = (request.POST.get("body") or "").strip()

    errors: dict[str, str] = {}
    if not title:
        errors["title"] = "Title is required."
    elif len(title) > MAX_TITLE_LEN:
        errors["title"] = f"Title must be at most {MAX_TITLE_LEN} characters."
    if not body:
        errors["body"] = "Body is required."
    elif len(body) > MAX_BODY_LEN:
        errors["body"] = f"Body must be at most {MAX_BODY_LEN} characters."

    upload_files = request.FILES.getlist("attachments")
    if len(upload_files) > settings.MAX_ATTACHMENTS_PER_TICKET:
        errors["attachments"] = (
            f"Maximum {settings.MAX_ATTACHMENTS_PER_TICKET} attachments allowed."
        )
    for f in upload_files:
        if f.size > settings.ATTACHMENTS_MAX_BYTES:
            errors["attachments"] = (
                f"{f.name} exceeds "
                f"{settings.ATTACHMENTS_MAX_BYTES // (1024 * 1024)} MB limit."
            )
            break
        if f.content_type not in settings.ATTACHMENTS_ALLOWED_CONTENT_TYPES:
            errors["attachments"] = f"{f.name}: unsupported file type."
            break
        magic_err = check_magic_bytes(f, f.content_type)
        if magic_err:
            errors["attachments"] = f"{f.name}: {magic_err}"
            break

    if errors:
        return render(request, "tickets/suggestion_form.html", {
            "mode": "create",
            "suggestion": None,
            "form_errors": errors,
            "form_values": {"title": title, "body": body},
        }, status=400)

    body_rendered = render_markdown(body)

    dto = suggestions_repo.create_suggestion(
        title=title,
        body=body,
        body_rendered=body_rendered,
        author_id=user.id,
        author_organization_id=user.organization_id,
    )

    if upload_files:
        storage = get_storage_adapter()
        for f in upload_files:
            try:
                key = storage.upload(
                    f.read(),
                    key_hint=f"suggestions/{dto.id}/{f.name}",
                    content_type=f.content_type,
                )
            except StorageError:
                logger.exception(
                    "Failed to upload attachment %s for suggestion %s",
                    f.name, dto.id,
                )
                continue
            suggestion_attachments_repo.create_attachment(
                suggestion_id=dto.id,
                uploaded_by_id=user.id,
                filename=f.name,
                content_type=f.content_type,
                supabase_key=key,
                size_bytes=f.size,
            )
            suggestion_events_repo.log_event(
                suggestion_id=dto.id,
                actor_id=user.id,
                action=SuggestionEventAction.ATTACHMENT_ADDED,
                new_value=f.name,
            )

    notification_dispatch.send_suggestion_posted_notification(dto)

    return redirect("suggestion_detail", ref=dto.reference_number)


@login_required
@ratelimit(key="user", rate="20/m", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def suggestion_edit_view(request, ref):
    """Edit title + body. Re-renders markdown."""
    user = request.user
    try:
        dto = suggestions_repo.get_suggestion_by_ref(
            ref, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Suggestion not found") from exc

    # Trust dto.can_edit. Do NOT re-compute permissions in the view using
    # dto.author_id, because the mapper SCRUBS author_id to None for
    # non-staff viewers. _assemble_detail already evaluated can_edit_suggestion
    # against the REAL ORM author_id before the mapper saw the data.
    if not dto.can_edit:
        return HttpResponseForbidden("Cannot edit this suggestion.")

    if request.method == "GET":
        return render(request, "tickets/suggestion_form.html", {
            "mode": "edit",
            "suggestion": dto,
            "form_errors": {},
            "form_values": {"title": dto.title, "body": dto.body},
            "expected_updated_at": dto.updated_at.isoformat(),
        })

    title = (request.POST.get("title") or "").strip()
    body = (request.POST.get("body") or "").strip()
    expected_updated_at_str = request.POST.get("expected_updated_at", "")

    errors: dict[str, str] = {}
    if not title:
        errors["title"] = "Title is required."
    elif len(title) > MAX_TITLE_LEN:
        errors["title"] = f"Title must be at most {MAX_TITLE_LEN} characters."
    if not body:
        errors["body"] = "Body is required."
    elif len(body) > MAX_BODY_LEN:
        errors["body"] = f"Body must be at most {MAX_BODY_LEN} characters."

    if errors:
        return render(request, "tickets/suggestion_form.html", {
            "mode": "edit",
            "suggestion": dto,
            "form_errors": errors,
            "form_values": {"title": title, "body": body},
            "expected_updated_at": expected_updated_at_str,
        }, status=400)

    expected_updated_at = None
    if expected_updated_at_str:
        try:
            expected_updated_at = datetime.fromisoformat(expected_updated_at_str)
        except ValueError:
            expected_updated_at = None

    body_rendered = render_markdown(body)
    try:
        suggestions_repo.update_suggestion(
            dto.id,
            {"title": title, "body": body, "body_rendered": body_rendered},
            expected_updated_at=expected_updated_at,
        )
    except StaleUpdateError:
        messages.error(
            request,
            "This suggestion was modified by another user. Please refresh and try again.",
        )
        return redirect("suggestion_detail", ref=ref)

    return redirect("suggestion_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="10/m", method="POST", block=True)
@require_POST
def suggestion_delete_view(request, ref):
    """Soft-delete a suggestion."""
    user = request.user
    try:
        dto = suggestions_repo.get_suggestion_by_ref(
            ref, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Suggestion not found") from exc

    if not dto.can_delete:
        return HttpResponseForbidden("Cannot delete this suggestion.")

    suggestions_repo.soft_delete_suggestion(
        dto.id,
        actor_id=user.id,
        actor_role=user.role,
    )
    return redirect("suggestion_board")


@login_required
@ratelimit(key="user", rate="20/m", method="POST", block=True)
@require_POST
def suggestion_transition_view(request, ref):
    """Change status (staff only). Clears votes atomically if leaving open."""
    user = request.user
    if not can_transition_suggestion(actor_role=user.role):
        return HttpResponseForbidden("Only staff can transition suggestions.")

    try:
        dto = suggestions_repo.get_suggestion_by_ref(
            ref, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Suggestion not found") from exc

    new_status = (request.POST.get("new_status") or "").strip()
    try:
        validate_transition(dto.status, new_status)
    except InvalidSuggestionTransitionError as exc:
        messages.error(request, str(exc))
        return redirect("suggestion_detail", ref=ref)

    old_status = dto.status

    updated = suggestions_repo.transition_suggestion(
        dto.id,
        new_status=new_status,
        actor_id=user.id,
    )

    events = suggestion_events_repo.list_events(dto.id)
    voter_ids: list[UUID] = []
    commenter_ids: list[UUID] = []
    for event in reversed(events):
        if event.action == SuggestionEventAction.STATUS_CHANGED and event.metadata:
            voter_ids = [UUID(uid) for uid in event.metadata.get("voter_user_ids", [])]
            commenter_ids = [UUID(uid) for uid in event.metadata.get("commenter_user_ids", [])]
            break

    notification_dispatch.send_suggestion_status_changed_notification(
        updated,
        old_status=old_status,
        new_status=new_status,
        voter_user_ids=voter_ids,
        commenter_user_ids=commenter_ids,
        actor_id=user.id,
    )

    return redirect("suggestion_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="120/m", method="POST", block=True)
@require_POST
def suggestion_vote_toggle_view(request, ref):
    """Vote on / unvote a suggestion. Atomically moves any existing vote."""
    user = request.user
    is_staff = user.role in STAFF_ROLES
    has_org = user.is_org_admin and user.organization_id is not None
    if not (is_staff or has_org):
        return HttpResponseForbidden("Cannot vote.")

    try:
        dto = suggestions_repo.get_suggestion_by_ref(
            ref, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Suggestion not found") from exc

    try:
        suggestion_votes_repo.vote_on_suggestion(
            user_id=user.id,
            suggestion_id=dto.id,
        )
    except VoteNotAllowedError:
        messages.error(request, "You can only vote on open suggestions.")
    except NotFoundError as exc:
        raise Http404("Suggestion not found") from exc

    next_url = request.POST.get("next") or request.META.get("HTTP_REFERER", "")
    if next_url and url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()},
    ):
        return HttpResponseRedirect(next_url)
    return redirect("suggestion_board")


@login_required
@ratelimit(key="user", rate="60/m", method="GET", block=True)
@require_GET
def suggestion_attachment_download_view(request, ref, attachment_id):
    """Redirect to Supabase signed URL for the attachment."""
    user = request.user
    if not can_view_suggestion_board(
        user_role=user.role,
        is_org_admin=user.is_org_admin,
        organization_id=user.organization_id,
    ):
        return HttpResponseForbidden("Cannot access attachments.")

    try:
        dto = suggestions_repo.get_suggestion_by_ref(
            ref, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Suggestion not found") from exc

    # Mirror the detail view's soft-delete gate: non-staff users cannot
    # download attachments from a soft-deleted suggestion via bookmarked URLs.
    is_staff_viewer = user.role in STAFF_ROLES
    if dto.is_deleted and not is_staff_viewer:
        raise Http404("Attachment not found")

    try:
        attachment = suggestion_attachments_repo.get_attachment(
            suggestion_id=dto.id,
            attachment_id=attachment_id,
        )
    except NotFoundError as exc:
        raise Http404("Attachment not found") from exc

    storage = get_storage_adapter()
    signed_url = storage.get_signed_url(attachment.supabase_key)
    return HttpResponseRedirect(signed_url)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_POST
def suggestion_comment_post_view(request, ref):
    """Post a new comment on a suggestion (with optional attachments)."""
    user = request.user
    if not can_comment_on_suggestion(
        user_role=user.role,
        is_org_admin=user.is_org_admin,
        organization_id=user.organization_id,
    ):
        return HttpResponseForbidden("Cannot comment.")

    try:
        dto = suggestions_repo.get_suggestion_by_ref(
            ref, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Suggestion not found") from exc

    is_staff_viewer = user.role in STAFF_ROLES
    if dto.is_deleted and not is_staff_viewer:
        raise Http404("Suggestion not found")

    body = (request.POST.get("body") or "").strip()
    if not body:
        messages.error(request, "Comment body is required.")
        return redirect("suggestion_detail", ref=ref)
    if len(body) > MAX_COMMENT_BODY_LEN:
        messages.error(
            request,
            f"Comment body must be at most {MAX_COMMENT_BODY_LEN} characters.",
        )
        return redirect("suggestion_detail", ref=ref)

    parent_id = request.POST.get("parent_id") or None
    parent_uuid: UUID | None = None
    if parent_id:
        try:
            parent_uuid = UUID(parent_id)
        except (TypeError, ValueError):
            messages.error(
                request,
                "The reply target was invalid. Please refresh and try again.",
            )
            return redirect("suggestion_detail", ref=ref)

    upload_files = request.FILES.getlist("attachments")
    if len(upload_files) > settings.MAX_ATTACHMENTS_PER_TICKET:
        messages.error(
            request,
            f"Maximum {settings.MAX_ATTACHMENTS_PER_TICKET} attachments allowed.",
        )
        return redirect("suggestion_detail", ref=ref)
    for f in upload_files:
        if f.size > settings.ATTACHMENTS_MAX_BYTES:
            messages.error(
                request,
                f"{f.name} exceeds "
                f"{settings.ATTACHMENTS_MAX_BYTES // (1024 * 1024)} MB limit.",
            )
            return redirect("suggestion_detail", ref=ref)
        if f.content_type not in settings.ATTACHMENTS_ALLOWED_CONTENT_TYPES:
            messages.error(request, f"{f.name}: unsupported file type.")
            return redirect("suggestion_detail", ref=ref)
        magic_err = check_magic_bytes(f, f.content_type)
        if magic_err:
            messages.error(request, f"{f.name}: {magic_err}")
            return redirect("suggestion_detail", ref=ref)

    body_rendered = render_markdown(body)
    timeline_side = compute_timeline_side(user.role)

    comment = suggestion_comments_repo.create_comment(
        suggestion_id=dto.id,
        author_id=user.id,
        body=body,
        body_rendered=body_rendered,
        parent_id=parent_uuid,
        timeline_side=timeline_side,
    )

    if upload_files:
        storage = get_storage_adapter()
        for f in upload_files:
            try:
                key = storage.upload(
                    f.read(),
                    key_hint=f"suggestion-comments/{comment.id}/{f.name}",
                    content_type=f.content_type,
                )
            except StorageError:
                logger.exception(
                    "Failed to upload comment attachment %s for comment %s",
                    f.name, comment.id,
                )
                continue
            suggestion_comment_attachments_repo.create_attachment(
                comment_id=comment.id,
                filename=f.name,
                content_type=f.content_type,
                file_key=key,
                size_bytes=f.size,
            )

    try:
        staff_dto = suggestions_repo.get_suggestion_by_ref(
            ref, viewer_role="admin", viewer_user_id=user.id,
        )
    except NotFoundError:
        logger.warning(
            "Suggestion %s not found after successful comment post", ref,
        )
        return redirect("suggestion_detail", ref=ref)

    previous_commenter_ids = suggestion_comments_repo.get_commenters(staff_dto.id)
    notification_dispatch.send_suggestion_comment_added_notification(
        comment, staff_dto,
        previous_commenter_ids=previous_commenter_ids,
        actor_id=user.id,
    )

    return redirect("suggestion_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_POST
def suggestion_comment_edit_view(request, ref, comment_id):
    """Edit own comment (or any, if staff). Defense-in-depth gates first."""
    user = request.user

    if not can_view_suggestion_board(
        user_role=user.role,
        is_org_admin=user.is_org_admin,
        organization_id=user.organization_id,
    ):
        return HttpResponseForbidden("Cannot edit comments.")

    try:
        suggestion_dto = suggestions_repo.get_suggestion_by_ref(
            ref, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Suggestion not found") from exc

    try:
        suggestion_comments_repo.get_comment(
            comment_id, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Comment not found") from exc

    real_comment = suggestion_comments_repo.get_comment(
        comment_id, viewer_role="admin", viewer_user_id=user.id,
    )

    if real_comment.suggestion_id != suggestion_dto.id:
        raise Http404("Comment not found")

    if real_comment.author_id is None:
        return HttpResponseForbidden("Cannot edit this comment.")
    if not can_edit_comment(
        editor_role=user.role,
        editor_id=user.id,
        author_id=real_comment.author_id,
    ):
        return HttpResponseForbidden("Cannot edit this comment.")

    body = (request.POST.get("body") or "").strip()
    if not body:
        messages.error(request, "Comment body is required.")
        return redirect("suggestion_detail", ref=ref)
    if len(body) > MAX_COMMENT_BODY_LEN:
        messages.error(
            request,
            f"Comment body must be at most {MAX_COMMENT_BODY_LEN} characters.",
        )
        return redirect("suggestion_detail", ref=ref)

    body_rendered = render_markdown(body)
    suggestion_comments_repo.edit_comment(
        comment_id,
        new_body=body,
        new_body_rendered=body_rendered,
        editor_id=user.id,
    )
    return redirect("suggestion_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_POST
def suggestion_comment_delete_view(request, ref, comment_id):
    """Soft-delete own comment (or any, if staff). Defense-in-depth gates first."""
    user = request.user

    if not can_view_suggestion_board(
        user_role=user.role,
        is_org_admin=user.is_org_admin,
        organization_id=user.organization_id,
    ):
        return HttpResponseForbidden("Cannot delete comments.")

    try:
        suggestion_dto = suggestions_repo.get_suggestion_by_ref(
            ref, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Suggestion not found") from exc

    try:
        suggestion_comments_repo.get_comment(
            comment_id, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Comment not found") from exc

    real_comment = suggestion_comments_repo.get_comment(
        comment_id, viewer_role="admin", viewer_user_id=user.id,
    )

    if real_comment.suggestion_id != suggestion_dto.id:
        raise Http404("Comment not found")

    if real_comment.author_id is None:
        return HttpResponseForbidden("Cannot delete this comment.")
    if not can_delete_comment(
        deleter_role=user.role,
        deleter_id=user.id,
        author_id=real_comment.author_id,
    ):
        return HttpResponseForbidden("Cannot delete this comment.")

    suggestion_comments_repo.soft_delete_comment(
        comment_id,
        deleter_id=user.id,
        deleter_role=user.role,
    )
    return redirect("suggestion_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="60/m", method="GET", block=True)
@require_GET
def suggestion_comment_attachment_download_view(
    request, ref, comment_id, attachment_id,
):
    """Redirect to Supabase signed URL for a comment attachment."""
    user = request.user
    if not can_view_suggestion_board(
        user_role=user.role,
        is_org_admin=user.is_org_admin,
        organization_id=user.organization_id,
    ):
        return HttpResponseForbidden("Cannot access attachments.")

    try:
        dto = suggestions_repo.get_suggestion_by_ref(
            ref, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Suggestion not found") from exc

    is_staff_viewer = user.role in STAFF_ROLES
    if dto.is_deleted and not is_staff_viewer:
        raise Http404("Attachment not found")

    try:
        comment = suggestion_comments_repo.get_comment(
            comment_id, viewer_role=user.role, viewer_user_id=user.id,
        )
    except NotFoundError as exc:
        raise Http404("Comment not found") from exc
    if comment.suggestion_id != dto.id:
        raise Http404("Attachment not found")
    if comment.is_deleted and not is_staff_viewer:
        raise Http404("Attachment not found")

    try:
        attachment = suggestion_comment_attachments_repo.get_attachment(
            comment_id=comment.id,
            attachment_id=attachment_id,
        )
    except NotFoundError as exc:
        raise Http404("Attachment not found") from exc

    storage = get_storage_adapter()
    signed_url = storage.get_signed_url(attachment.file_key)
    return HttpResponseRedirect(signed_url)
