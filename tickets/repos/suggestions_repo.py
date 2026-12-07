"""
Suggestion repository — CRUD for the Suggestion model.

All ORM access is encapsulated here. Callers receive only Pydantic DTOs.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime
from uuid import UUID

from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from tickets.constants.suggestion_events import SuggestionEventAction
from tickets.models import (
    Suggestion,
    SuggestionComment,
    SuggestionDescriptionVersion,
    SuggestionEvent,
    SuggestionVote,
)
from tickets.repos.errors import (
    ConflictError,
    NotFoundError,
    StaleUpdateError,
    WriteFailedError,
)
from tickets.repos.mappers import suggestion_to_detail, suggestion_to_summary
from tickets.repos.suggestion_comments_repo import count_comments
from tickets.repos.suggestion_votes_repo import count_votes, user_has_voted_for
from tickets.services.suggestion_permissions import (
    can_delete_suggestion,
    can_edit_suggestion,
    can_transition_suggestion,
)
from tickets.services.suggestion_transitions import will_clear_votes
from tickets.types.repo_dto import SuggestionDetail, SuggestionSummary

logger = logging.getLogger(__name__)


# Allowlist for update_suggestion — only editable business fields.
# Deletion fields are NOT in the allowlist (use soft_delete_suggestion).
_UPDATE_ALLOWLIST = frozenset({"title", "body", "body_rendered", "status"})

_SELECT_RELATED = ("author", "author_organization")


def _generate_random_reference() -> int:
    """Generate a random 8-digit reference number, pre-checking for collisions.

    Range: 10 000 000 – 99 999 998 (about 90M values). The exists() check is
    an optimistic filter; the unique DB constraint on Suggestion.reference_number
    is the true concurrency guard.
    """
    for _ in range(10):
        num = secrets.randbelow(90_000_000) + 10_000_000
        if not Suggestion.objects.filter(reference_number=num).exists():
            return num
    raise WriteFailedError(
        "Could not generate unique suggestion reference number after 10 attempts."
    )


def _compute_permissions(
    *,
    viewer_role: str,
    viewer_user_id: UUID | None,
    author_id: UUID,
    status: str,
    has_comments: bool,
) -> tuple[bool, bool, bool]:
    """Return (can_edit, can_delete, can_transition) for a viewer."""
    if viewer_user_id is None:
        can_edit = False
        can_delete = False
    else:
        can_edit = can_edit_suggestion(
            editor_role=viewer_role,
            editor_id=viewer_user_id,
            author_id=author_id,
            suggestion_status=status,
            has_comments=has_comments,
        )
        can_delete = can_delete_suggestion(
            deleter_role=viewer_role,
            deleter_id=viewer_user_id,
            author_id=author_id,
            suggestion_status=status,
            has_comments=has_comments,
        )
    can_transition = can_transition_suggestion(actor_role=viewer_role)
    return can_edit, can_delete, can_transition


def get_suggestion_last_activity(suggestion_id: UUID) -> datetime | None:
    """Return the max of updated_at, latest comment, latest event for one suggestion."""
    result = _compute_last_activity_batch([suggestion_id])
    return result.get(suggestion_id)


def _compute_last_activity_batch(
    suggestion_ids: list[UUID],
) -> dict[UUID, datetime | None]:
    """Batched last-activity computation to avoid N+1 queries."""
    if not suggestion_ids:
        return {}

    rows = (
        Suggestion.objects
        .filter(id__in=suggestion_ids)
        .annotate(
            latest_comment=Max(
                "comments__created_at",
                filter=Q(comments__is_deleted=False),
            ),
            latest_event=Max("events__created_at"),
        )
        .only("id", "updated_at")
    )
    result: dict[UUID, datetime | None] = {}
    for r in rows:
        candidates = [
            r.updated_at,
            getattr(r, "latest_comment", None),
            getattr(r, "latest_event", None),
        ]
        non_null = [c for c in candidates if c is not None]
        result[r.id] = max(non_null) if non_null else None
    return result


def create_suggestion(
    *,
    title: str,
    body: str,
    body_rendered: str,
    author_id: UUID,
    author_organization_id: UUID,
) -> SuggestionDetail:
    """Persist a new suggestion and log the creation event. Returns DTO."""
    max_attempts = 3
    for attempt in range(max_attempts):
        try:
            with transaction.atomic():
                ref_num = _generate_random_reference()
                suggestion = Suggestion.objects.create(
                    reference_number=ref_num,
                    title=title,
                    body=body,
                    body_rendered=body_rendered,
                    author_id=author_id,
                    author_organization_id=author_organization_id,
                    status=Suggestion.Status.OPEN,
                )
                SuggestionEvent.objects.create(
                    suggestion_id=suggestion.id,
                    actor_id=author_id,
                    action=SuggestionEventAction.CREATED,
                    new_value=f"SG-{ref_num:08d}",
                )
                logger.info(
                    "Created suggestion SG-%08d (id=%s)", ref_num, suggestion.id,
                )
                s = (
                    Suggestion.objects
                    .select_related(*_SELECT_RELATED)
                    .get(pk=suggestion.id)
                )
                return suggestion_to_detail(
                    s,
                    viewer_role="admin",
                    viewer_user_id=author_id,
                    vote_count=0,
                    comment_count=0,
                    last_activity_at=None,
                    viewer_has_voted=False,
                    can_edit=True,
                    can_delete=True,
                    can_transition=True,
                )
        except IntegrityError as exc:
            if attempt < max_attempts - 1:
                logger.warning(
                    "Suggestion ref collision on attempt %d: %s",
                    attempt + 1, exc,
                )
                continue
            logger.error(
                "Integrity error creating suggestion after %d attempts: %s",
                max_attempts, exc,
            )
            raise ConflictError(f"Suggestion creation conflict: {exc}") from exc
        except DatabaseError as exc:
            logger.error("Database error creating suggestion: %s", exc)
            raise WriteFailedError(f"Suggestion creation failed: {exc}") from exc

    raise WriteFailedError(
        "Suggestion creation failed after maximum retry attempts."
    )


def get_suggestion(
    suggestion_id: UUID,
    *,
    viewer_role: str,
    viewer_user_id: UUID | None,
) -> SuggestionDetail:
    """Fetch a single suggestion by id and return a DTO for the viewer."""
    try:
        s = (
            Suggestion.objects
            .select_related(*_SELECT_RELATED)
            .get(pk=suggestion_id)
        )
    except Suggestion.DoesNotExist as exc:
        raise NotFoundError("Suggestion", str(suggestion_id)) from exc

    return _assemble_detail(s, viewer_role=viewer_role, viewer_user_id=viewer_user_id)


def get_suggestion_by_ref(
    ref: int,
    *,
    viewer_role: str,
    viewer_user_id: UUID | None,
) -> SuggestionDetail:
    """Fetch a suggestion by human reference number (8-digit integer)."""
    try:
        s = (
            Suggestion.objects
            .select_related(*_SELECT_RELATED)
            .get(reference_number=ref)
        )
    except Suggestion.DoesNotExist as exc:
        raise NotFoundError("Suggestion", f"ref={ref}") from exc

    return _assemble_detail(s, viewer_role=viewer_role, viewer_user_id=viewer_user_id)


def _assemble_detail(
    s: Suggestion,
    *,
    viewer_role: str,
    viewer_user_id: UUID | None,
) -> SuggestionDetail:
    """Compute viewer-dependent fields and return a SuggestionDetail DTO."""
    vote_count = count_votes(s.id)
    comment_count = count_comments(s.id)
    last_activity = get_suggestion_last_activity(s.id)
    viewer_has_voted = user_has_voted_for(viewer_user_id, s.id)
    can_edit, can_delete, can_transition = _compute_permissions(
        viewer_role=viewer_role,
        viewer_user_id=viewer_user_id,
        author_id=s.author_id,
        status=s.status,
        has_comments=comment_count > 0,
    )
    return suggestion_to_detail(
        s,
        viewer_role=viewer_role,
        viewer_user_id=viewer_user_id,
        vote_count=vote_count,
        comment_count=comment_count,
        last_activity_at=last_activity,
        viewer_has_voted=viewer_has_voted,
        can_edit=can_edit,
        can_delete=can_delete,
        can_transition=can_transition,
    )


_ORDERING_ALLOWLIST: dict[str, list[str]] = {
    "-vote_count": ["-vote_count", "-created_at"],
    "vote_count": ["vote_count", "-created_at"],
    "-created_at": ["-created_at"],
    "created_at": ["created_at"],
    "-comment_count": ["-comment_count", "-created_at"],
    "comment_count": ["comment_count", "-created_at"],
    "reference_number": ["reference_number"],
    "-reference_number": ["-reference_number"],
    "title": ["title"],
    "-title": ["-title"],
    "status": ["status", "-created_at"],
    "-status": ["-status", "-created_at"],
    "updated_at": ["updated_at"],
    "-updated_at": ["-updated_at"],
}


def list_suggestions(
    *,
    viewer_role: str,
    viewer_user_id: UUID | None,
    search: str | None = None,
    status: str | None = None,
    hide_shipped: bool = False,
    hide_declined: bool = False,
    ordering: str = "-vote_count",
    limit: int = 25,
    offset: int = 0,
) -> list[SuggestionSummary]:
    """Return a page of suggestion summaries matching filters."""
    qs = (
        Suggestion.objects
        .filter(is_deleted=False)
        .select_related(*_SELECT_RELATED)
        .annotate(
            _vote_count=Count("votes", distinct=True),
            _comment_count=Count(
                "comments",
                filter=Q(comments__is_deleted=False),
                distinct=True,
            ),
        )
    )

    if status:
        qs = qs.filter(status=status)
    if hide_shipped:
        qs = qs.exclude(status="shipped")
    if hide_declined:
        qs = qs.exclude(status="declined")
    if search:
        qs = qs.filter(Q(title__icontains=search) | Q(body__icontains=search))

    order_fields = _ORDERING_ALLOWLIST.get(
        ordering, ["-vote_count", "-created_at"],
    )
    # Translate public ordering keys to the annotated private names.
    mapped_order = [
        f.replace("vote_count", "_vote_count").replace("comment_count", "_comment_count")
        for f in order_fields
    ]
    qs = qs.order_by(*mapped_order)
    qs = qs[offset:offset + limit]
    rows = list(qs)

    voted_ids: set[UUID] = set()
    if viewer_user_id is not None and rows:
        voted_ids = set(
            SuggestionVote.objects
            .filter(
                user_id=viewer_user_id,
                suggestion_id__in=[r.id for r in rows],
            )
            .values_list("suggestion_id", flat=True)
        )

    last_activity_map = _compute_last_activity_batch([r.id for r in rows])

    return [
        suggestion_to_summary(
            r,
            viewer_role=viewer_role,
            vote_count=r._vote_count,
            comment_count=r._comment_count,
            viewer_has_voted=(r.id in voted_ids),
            last_activity_at=last_activity_map.get(r.id),
        )
        for r in rows
    ]


def count_suggestions(
    *,
    viewer_role: str,
    viewer_user_id: UUID | None,
    search: str | None = None,
    status: str | None = None,
    hide_shipped: bool = False,
    hide_declined: bool = False,
) -> int:
    """Count suggestions matching the same filters as list_suggestions."""
    qs = Suggestion.objects.filter(is_deleted=False)
    if status:
        qs = qs.filter(status=status)
    if hide_shipped:
        qs = qs.exclude(status="shipped")
    if hide_declined:
        qs = qs.exclude(status="declined")
    if search:
        qs = qs.filter(Q(title__icontains=search) | Q(body__icontains=search))
    return qs.count()


def update_suggestion(
    suggestion_id: UUID,
    changes: dict,
    *,
    expected_updated_at: datetime | None = None,
) -> SuggestionDetail:
    """Update a suggestion's editable fields with optional optimistic locking."""
    disallowed = set(changes.keys()) - _UPDATE_ALLOWLIST
    if disallowed:
        raise ValueError(
            f"Disallowed update keys: {sorted(disallowed)}. "
            f"Allowed: {sorted(_UPDATE_ALLOWLIST)}"
        )

    with transaction.atomic():
        try:
            s = (
                Suggestion.objects
                .select_for_update()
                .select_related(*_SELECT_RELATED)
                .get(pk=suggestion_id)
            )
        except Suggestion.DoesNotExist as exc:
            raise NotFoundError("Suggestion", str(suggestion_id)) from exc

        if expected_updated_at is not None and s.updated_at != expected_updated_at:
            raise StaleUpdateError()

        body_changed = "body" in changes and changes["body"] != s.body
        title_changed = "title" in changes and changes["title"] != s.title

        if body_changed:
            current_max = (
                SuggestionDescriptionVersion.objects
                .filter(suggestion_id=suggestion_id)
                .aggregate(max_v=Max("version_number"))["max_v"]
            )
            next_version = (current_max or 0) + 1
            SuggestionDescriptionVersion.objects.create(
                suggestion_id=suggestion_id,
                version_number=next_version,
                body=s.body,
                edited_by_id=None,
            )
            SuggestionEvent.objects.create(
                suggestion_id=suggestion_id,
                actor_id=None,
                action=SuggestionEventAction.EDITED,
                metadata={"field": "body", "version_number": next_version},
            )

        if title_changed:
            SuggestionEvent.objects.create(
                suggestion_id=suggestion_id,
                actor_id=None,
                action=SuggestionEventAction.EDITED,
                new_value=changes["title"],
                old_value=s.title,
                metadata={"field": "title"},
            )

        for key, value in changes.items():
            setattr(s, key, value)
        s.save(update_fields=list(changes.keys()) + ["updated_at"])

    return get_suggestion(
        suggestion_id,
        viewer_role="admin",
        viewer_user_id=None,
    )


def transition_suggestion(
    suggestion_id: UUID,
    *,
    new_status: str,
    actor_id: UUID,
) -> SuggestionDetail:
    """Atomically transition status, snapshot voters/commenters, clear votes if needed."""
    with transaction.atomic():
        try:
            suggestion = (
                Suggestion.objects
                .select_for_update()
                .select_related(*_SELECT_RELATED)
                .get(pk=suggestion_id)
            )
        except Suggestion.DoesNotExist as exc:
            raise NotFoundError("Suggestion", str(suggestion_id)) from exc

        old_status = suggestion.status

        voter_ids = list(
            SuggestionVote.objects
            .filter(suggestion_id=suggestion_id)
            .values_list("user_id", flat=True)
        )
        commenter_ids = list(
            SuggestionComment.objects
            .filter(suggestion_id=suggestion_id, is_deleted=False)
            .exclude(author_id__isnull=True)
            .values_list("author_id", flat=True)
            .distinct()
        )
        vote_count_before_clear = len(voter_ids)

        SuggestionEvent.objects.create(
            suggestion_id=suggestion_id,
            actor_id=actor_id,
            action=SuggestionEventAction.STATUS_CHANGED,
            old_value=old_status,
            new_value=new_status,
            metadata={
                "voter_user_ids": [str(uid) for uid in voter_ids],
                "commenter_user_ids": [str(uid) for uid in commenter_ids],
                "vote_count_before_clear": vote_count_before_clear,
            },
        )

        cleared_count = 0
        if will_clear_votes(old_status, new_status):
            SuggestionVote.objects.filter(suggestion_id=suggestion_id).delete()
            cleared_count = vote_count_before_clear

        suggestion.status = new_status
        suggestion.save(update_fields=["status", "updated_at"])

        logger.info(
            "Suggestion %s transitioned %s -> %s (cleared %d votes)",
            suggestion.ref, old_status, new_status, cleared_count,
        )

    return get_suggestion(
        suggestion_id,
        viewer_role="admin",
        viewer_user_id=actor_id,
    )


def soft_delete_suggestion(
    suggestion_id: UUID,
    *,
    actor_id: UUID,
    actor_role: str,
) -> None:
    """Idempotent soft-delete of a suggestion with audit event."""
    with transaction.atomic():
        try:
            s = (
                Suggestion.objects
                .select_for_update()
                .get(pk=suggestion_id)
            )
        except Suggestion.DoesNotExist as exc:
            raise NotFoundError("Suggestion", str(suggestion_id)) from exc

        if s.is_deleted:
            return

        s.is_deleted = True
        s.deleted_by_id = actor_id
        s.deleted_by_role = actor_role
        s.deleted_at = timezone.now()
        s.save(update_fields=[
            "is_deleted",
            "deleted_by",
            "deleted_by_role",
            "deleted_at",
            "updated_at",
        ])

        SuggestionEvent.objects.create(
            suggestion_id=suggestion_id,
            actor_id=actor_id,
            action=SuggestionEventAction.DELETED,
        )


def get_user_current_vote_suggestion(user_id: UUID) -> SuggestionSummary | None:
    """Return the (summary of) the single suggestion the user currently votes on."""
    vote = (
        SuggestionVote.objects
        .filter(user_id=user_id)
        .select_related(
            "suggestion",
            "suggestion__author",
            "suggestion__author_organization",
        )
        .first()
    )
    if vote is None:
        return None
    s = vote.suggestion
    return suggestion_to_summary(
        s,
        viewer_role="admin",
        vote_count=count_votes(s.id),
        comment_count=count_comments(s.id),
        viewer_has_voted=True,
        last_activity_at=get_suggestion_last_activity(s.id),
    )
