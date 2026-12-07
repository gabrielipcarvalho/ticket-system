"""
Mappers: ORM model instances → Pydantic read-side DTOs.

These functions are the ONLY place where ORM objects are converted
to DTOs. They live inside repos/ because ORM imports are confined here.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from tickets.constants.impact_scope import IMPACT_SCOPE_CHOICES
from tickets.models import (
    Attachment,
    ChecklistItem,
    Comment,
    CommentAttachment,
    CommentVersion,
    DescriptionVersion,
    EventLog,
    Organization,
    Suggestion,
    SuggestionAttachment,
    SuggestionComment,
    SuggestionCommentAttachment,
    SuggestionEvent,
    SuggestionVote,
    Ticket,
    TicketAssignee,
    TicketChecklist,
    TicketCustomField,
    TicketCustomFieldValue,
    TicketLabel,
    TicketLabelAssignment,
    TicketParticipant,
)
import re

_MD_STRIP_PATTERNS = [
    (re.compile(r'^#{1,6}\s+', re.MULTILINE), ''),  # headings
    (re.compile(r'\*\*(.+?)\*\*'), r'\1'),  # bold
    (re.compile(r'\*(.+?)\*'), r'\1'),  # italic
    (re.compile(r'`(.+?)`'), r'\1'),  # inline code
    (re.compile(r'~~(.+?)~~'), r'\1'),  # strikethrough
    (re.compile(r'\[([^\]]+)\]\([^)]+\)'), r'\1'),  # links [text](url)
    (re.compile(r'^[-*+]\s+', re.MULTILINE), ''),  # bullet lists
    (re.compile(r'^\d+\.\s+', re.MULTILINE), ''),  # numbered lists
    (re.compile(r'^>\s+', re.MULTILINE), ''),  # blockquotes
]


def _strip_markdown(text: str) -> str:
    """Strip common markdown syntax for plain text preview."""
    for pattern, replacement in _MD_STRIP_PATTERNS:
        text = pattern.sub(replacement, text)
    return text.strip()


from tickets.types.repo_dto import (
    AssigneeInfo,
    AttachmentInfo,
    ChecklistDetail,
    ChecklistItemDetail,
    CommentAttachmentInfo,
    CustomFieldDetail,
    CustomFieldValueDetail,
    CommentDetail,
    CommentSummary,
    CommentVersionDetail,
    DescriptionVersionDetail,
    EventLogDetail,
    LabelAssignmentInfo,
    LabelDetail,
    OrganizationSummary,
    ParticipantInfo,
    SuggestionAttachmentInfo,
    SuggestionCommentAttachmentInfo,
    SuggestionCommentDetail,
    SuggestionDetail,
    SuggestionEventDetail,
    SuggestionSummary,
    SuggestionVoteInfo,
    TicketDetail,
    UserDetail,
)


def ticket_to_dto(t: Ticket, *, assignees: list[AssigneeInfo] | None = None) -> TicketDetail:
    """Map a Ticket ORM instance to a TicketDetail DTO.

    `assignees` populates the multi-assignee read field. Default None
    leaves DTO `.assignees` as `[]` — backward-compatible for callers that don't pre-fetch.
    """
    requester = getattr(t, "requester", None)
    organization = getattr(t, "organization", None)
    assignee = getattr(t, "assignee", None)

    return TicketDetail(
        id=t.id,
        reference_number=t.reference_number,
        title=t.title,
        description=t.description,
        pathway=t.pathway,
        category=t.category,
        subcategory=t.subcategory,
        subcategory_detail=t.subcategory_detail,
        status=t.status,
        urgency=t.urgency,
        requester_id=t.requester_id,
        organization_id=t.organization_id,
        assignee_id=t.assignee_id,
        opened_on_behalf=t.opened_on_behalf,
        service_line=t.service_line,
        resolution_type=t.resolution_type,
        affected_person=t.affected_person,
        desired_outcome=t.desired_outcome,
        already_tried=t.already_tried,
        impact_scope=t.impact_scope,
        impact_scope_display=dict(IMPACT_SCOPE_CHOICES).get(t.impact_scope, ""),
        source_url=t.source_url,
        ai_triage=t.ai_triage,
        created_at=t.created_at,
        updated_at=t.updated_at,
        resolved_at=t.resolved_at,
        triaged_at=t.triaged_at,
        started_at=t.started_at,
        due_date=t.due_date,
        requester_name=requester.full_name if requester else "",
        requester_email=requester.email if requester else "",
        organization_name=organization.name if organization else "",
        organization_slug=organization.slug if organization else "",
        organization_tier=organization.tier if organization else "",
        assignee_name=assignee.full_name if assignee else "",
        assignee_email=assignee.email if assignee else "",
        assignees=assignees or [],
    )


def assignee_to_dto(a: TicketAssignee) -> AssigneeInfo:
    """Map a TicketAssignee ORM instance to an AssigneeInfo DTO.

    Expects `a.user` populated via select_related — falls back to empty strings for
    full_name/email/role if the user is unfetched (graceful degradation).
    """
    user = getattr(a, "user", None)
    return AssigneeInfo(
        id=a.id,
        ticket_id=a.ticket_id,
        user_id=a.user_id,
        user_full_name=user.full_name if user else "",
        user_email=user.email if user else "",
        user_role=user.role if user else "",
        assigned_by_id=a.assigned_by_id,
        assigned_at=a.assigned_at,
    )


def organization_to_dto(o: Organization) -> OrganizationSummary:
    """Map an Organization ORM instance to an OrganizationSummary DTO."""
    return OrganizationSummary(
        id=o.id,
        name=o.name,
        slug=o.slug,
        tier=o.tier,
        client_profile=o.client_profile,
        allowed_email_domains=o.allowed_email_domains,
        product_instance_url=o.product_instance_url,
        is_active=o.is_active,
        created_at=o.created_at,
        updated_at=o.updated_at,
    )


def participant_to_dto(p: TicketParticipant) -> ParticipantInfo:
    """Map a TicketParticipant ORM instance to a ParticipantInfo DTO.

    Expects select_related("user") for user_role population; gracefully
    falls back to "" when user is not loaded or is None.
    """
    user = getattr(p, "user", None)
    return ParticipantInfo(
        id=p.id,
        ticket_id=p.ticket_id,
        user_id=p.user_id,
        email=p.email,
        role=p.role,
        added_by_id=p.added_by_id,
        is_active=p.is_active,
        notification_token=p.notification_token,
        user_role=user.role if user else "",
        is_bcc=p.is_bcc,
        last_viewed_at=p.last_viewed_at,
        added_at=p.added_at,
    )


def attachment_to_dto(a: Attachment) -> AttachmentInfo:
    """Map an Attachment ORM instance to an AttachmentInfo DTO."""
    return AttachmentInfo(
        id=a.id,
        ticket_id=a.ticket_id,
        uploaded_by_id=a.uploaded_by_id,
        filename=a.filename,
        content_type=a.content_type,
        supabase_key=a.supabase_key,
        size_bytes=a.size_bytes,
        created_at=a.created_at,
    )


def eventlog_to_dto(e: EventLog) -> EventLogDetail:
    """Map an EventLog ORM instance to an EventLogDetail DTO."""
    return EventLogDetail(
        id=e.id,
        ticket_id=e.ticket_id,
        actor_id=e.actor_id,
        action=e.action,
        old_value=e.old_value,
        new_value=e.new_value,
        metadata=e.metadata,
        created_at=e.created_at,
    )


def user_to_dto(u) -> UserDetail:
    """Map a User ORM instance to a UserDetail DTO."""
    org = getattr(u, "organization", None)
    return UserDetail(
        id=u.id,
        email=u.email,
        first_name=u.first_name,
        last_name=u.last_name,
        full_name=u.full_name,
        role=u.role,
        is_org_admin=u.is_org_admin,
        is_active=u.is_active,
        is_superuser=u.is_superuser,
        organization_id=u.organization_id,
        organization_name=org.name if org else "",
        created_at=u.created_at,
    )


def comment_to_detail(c: Comment, thread_root_id: UUID | None = None) -> CommentDetail:
    """Map a Comment ORM instance to a CommentDetail DTO.

    Expects select_related("author", "parent", "parent__author") to have
    been called on the queryset.

    thread_root_id is computed by the repo layer after fetching all comments,
    to avoid N+1 queries from walking parent chains individually.
    """
    author = getattr(c, "author", None)

    # Parent preview fields
    parent = getattr(c, "parent", None)
    parent_body_preview = ""
    parent_author_name = ""
    parent_sequence_number = None

    if parent is not None:
        parent_sequence_number = parent.sequence_number
        if parent.is_deleted:
            parent_body_preview = "[This comment has been removed]"
        else:
            parent_body_preview = _strip_markdown(parent.body[:200])
            parent_author = getattr(parent, "author", None)
            parent_author_name = parent_author.full_name if parent_author else ""

    return CommentDetail(
        id=c.id,
        ticket_id=c.ticket_id,
        author_id=c.author_id,
        author_name=author.full_name if author else "",
        author_email=author.email if author else "",
        author_role=author.role if author else "",
        author_org_id=author.organization_id if author else None,
        comment_type=c.comment_type,
        body=c.body,
        body_rendered=c.body_rendered,
        parent_id=c.parent_id,
        sequence_number=c.sequence_number,
        internal_sequence_number=c.internal_sequence_number,
        timeline_side=c.timeline_side,
        is_deleted=c.is_deleted,
        deleted_by_id=c.deleted_by_id,
        deleted_by_role=c.deleted_by_role,
        deleted_at=c.deleted_at,
        is_edited=getattr(c, "_has_versions", False),
        created_at=c.created_at,
        updated_at=c.updated_at,
        parent_body_preview=parent_body_preview,
        parent_author_name=parent_author_name,
        parent_sequence_number=parent_sequence_number,
        thread_root_id=thread_root_id,
    )


def comment_to_summary(c: Comment) -> CommentSummary:
    """Map a Comment ORM instance to a CommentSummary DTO (lightweight)."""
    author = getattr(c, "author", None)
    raw_preview = c.body[:200].strip() if c.body else ""
    return CommentSummary(
        id=c.id,
        ticket_id=c.ticket_id,
        author_name=author.full_name if author else "",
        comment_type=c.comment_type,
        sequence_number=c.sequence_number,
        body_preview=raw_preview,
        is_deleted=c.is_deleted,
        created_at=c.created_at,
    )


def comment_version_to_detail(v: CommentVersion) -> CommentVersionDetail:
    """Map a CommentVersion ORM instance to a CommentVersionDetail DTO.

    Expects select_related("edited_by") on the queryset.
    """
    editor = getattr(v, "edited_by", None)
    return CommentVersionDetail(
        id=v.id,
        comment_id=v.comment_id,
        version_number=v.version_number,
        body=v.body,
        edited_by_id=v.edited_by_id,
        edited_by_name=editor.full_name if editor else "",
        edited_at=v.edited_at,
    )


def description_version_to_detail(v: DescriptionVersion) -> DescriptionVersionDetail:
    """Map a DescriptionVersion ORM instance to a DescriptionVersionDetail DTO.

    Expects select_related("edited_by") on the queryset.
    """
    editor = getattr(v, "edited_by", None)
    return DescriptionVersionDetail(
        id=v.id,
        ticket_id=v.ticket_id,
        version_number=v.version_number,
        body=v.body,
        edited_by_id=v.edited_by_id,
        edited_by_name=editor.full_name if editor else "",
        edited_at=v.edited_at,
    )


def comment_attachment_to_dto(a: CommentAttachment) -> CommentAttachmentInfo:
    """Map a CommentAttachment ORM instance to a CommentAttachmentInfo DTO.

    Expects select_related("comment", "comment__author") on the queryset
    when comment_type and comment_author_name are needed.
    """
    comment = getattr(a, "comment", None)
    comment_type = ""
    comment_author_name = ""
    if comment is not None:
        comment_type = comment.comment_type
        author = getattr(comment, "author", None)
        comment_author_name = author.full_name if author else ""

    return CommentAttachmentInfo(
        id=a.id,
        comment_id=a.comment_id,
        file_key=a.file_key,
        filename=a.filename,
        content_type=a.content_type,
        size_bytes=a.size_bytes,
        created_at=a.created_at,
        comment_type=comment_type,
        comment_author_name=comment_author_name,
    )


# ── Label Mappers ──────────────────────────────────────────────────


def label_to_dto(label: TicketLabel) -> LabelDetail:
    """Map a TicketLabel ORM instance to a LabelDetail DTO."""
    return LabelDetail(
        id=label.id,
        name=label.name,
        colour=label.colour,
        description=label.description,
        organization_id=label.organization_id,
        created_by_id=label.created_by_id,
        created_at=label.created_at,
    )


def label_assignment_to_dto(a: TicketLabelAssignment) -> LabelAssignmentInfo:
    """Map a TicketLabelAssignment ORM instance to a LabelAssignmentInfo DTO."""
    label = getattr(a, "label", None)
    return LabelAssignmentInfo(
        id=a.id,
        ticket_id=a.ticket_id,
        label_id=a.label_id,
        label_name=label.name if label else "",
        label_colour=label.colour if label else "#8b5cf6",
        assigned_by_id=a.assigned_by_id,
        assigned_at=a.assigned_at,
    )


# ── Checklist Mappers ──────────────────────────────────────────────


def checklist_item_to_dto(item: ChecklistItem) -> ChecklistItemDetail:
    """Map a ChecklistItem ORM instance to DTO."""
    return ChecklistItemDetail(
        id=item.id,
        checklist_id=item.checklist_id,
        text=item.text,
        is_completed=item.is_completed,
        completed_by_id=item.completed_by_id,
        completed_at=item.completed_at,
        position=item.position,
        created_at=item.created_at,
    )


def checklist_to_dto(cl: TicketChecklist, items: list | None = None) -> ChecklistDetail:
    """Map a TicketChecklist ORM instance to DTO with items."""
    if items is None:
        items = list(cl.items.all().order_by("position", "created_at"))
    return ChecklistDetail(
        id=cl.id,
        ticket_id=cl.ticket_id,
        title=cl.title,
        position=cl.position,
        created_by_id=cl.created_by_id,
        created_at=cl.created_at,
        items=[checklist_item_to_dto(i) for i in items],
    )


# ── Custom Field Mappers ───────────────────────────────────────────


def custom_field_to_dto(f: TicketCustomField) -> CustomFieldDetail:
    """Map a TicketCustomField ORM instance to DTO."""
    return CustomFieldDetail(
        id=f.id,
        name=f.name,
        field_type=f.field_type,
        description=f.description,
        options=f.options,
        is_required=f.is_required,
        show_on_card=f.show_on_card,
        is_filterable=f.is_filterable,
        organization_id=f.organization_id,
        position=f.position,
        created_at=f.created_at,
    )


def custom_field_value_to_dto(v: TicketCustomFieldValue) -> CustomFieldValueDetail:
    """Map a TicketCustomFieldValue ORM instance to DTO."""
    field = getattr(v, "field", None)
    display = ""
    if field:
        if field.field_type == "checkbox":
            display = "Yes" if v.value_boolean else "No"
        elif field.field_type == "number" and v.value_number is not None:
            display = str(v.value_number)
        elif field.field_type == "date" and v.value_date:
            display = v.value_date.strftime("%Y-%m-%d")
        else:
            display = v.value_text or ""
    return CustomFieldValueDetail(
        id=v.id,
        ticket_id=v.ticket_id,
        field_id=v.field_id,
        field_name=field.name if field else "",
        field_type=field.field_type if field else "",
        value_text=v.value_text,
        value_number=float(v.value_number) if v.value_number is not None else None,
        value_date=v.value_date,
        value_boolean=v.value_boolean,
        display_value=display,
    )


# ─────────────────────────────────────────────────────────────────────
# Suggestion Board mappers
#
# Anonymity is enforced HERE at the mapper layer. Client org_admins
# never see real author identities in the DTOs they receive, even if
# a future JSON API exposes them. Templates read whatever the mapper
# produced — they do not conditionally hide fields.
# ─────────────────────────────────────────────────────────────────────


_SUGG_STAFF_ROLES = {"staff", "admin"}


def suggestion_to_detail(
    s: Suggestion,
    *,
    viewer_role: str,
    viewer_user_id: UUID | None,
    vote_count: int,
    comment_count: int,
    last_activity_at: datetime | None,
    viewer_has_voted: bool,
    can_edit: bool,
    can_delete: bool,
    can_transition: bool,
) -> SuggestionDetail:
    """Map a Suggestion ORM instance to a SuggestionDetail DTO.

    Expects s pre-loaded with select_related("author", "author_organization").
    Scrubs author fields for non-staff viewers.
    """
    is_staff_viewer = viewer_role in _SUGG_STAFF_ROLES

    if is_staff_viewer:
        author = getattr(s, "author", None)
        org = getattr(s, "author_organization", None)
        author_id = s.author_id
        author_name = author.full_name if author else ""
        author_email = author.email if author else ""
        author_role = author.role if author else ""
        author_org_id = s.author_organization_id
        author_org_name = org.name if org else ""
        author_org_slug = org.slug if org else ""
    else:
        author_id = None
        author_name = ""
        author_email = ""
        author_role = ""
        author_org_id = None
        author_org_name = ""
        author_org_slug = ""

    return SuggestionDetail(
        id=s.id,
        reference_number=s.reference_number,
        title=s.title,
        body=s.body,
        body_rendered=s.body_rendered,
        status=s.status,
        author_id=author_id,
        author_name=author_name,
        author_email=author_email,
        author_role=author_role,
        author_organization_id=author_org_id,
        author_organization_name=author_org_name,
        author_organization_slug=author_org_slug,
        is_deleted=s.is_deleted,
        deleted_by_id=s.deleted_by_id,
        deleted_at=s.deleted_at,
        vote_count=vote_count,
        comment_count=comment_count,
        last_activity_at=last_activity_at,
        viewer_has_voted=viewer_has_voted,
        can_edit=can_edit,
        can_delete=can_delete,
        can_transition=can_transition,
        created_at=s.created_at,
        updated_at=s.updated_at,
    )


def suggestion_to_summary(
    s: Suggestion,
    *,
    viewer_role: str,
    vote_count: int,
    comment_count: int,
    viewer_has_voted: bool,
    last_activity_at: datetime | None,
) -> SuggestionSummary:
    """Map a Suggestion ORM instance to a lightweight SuggestionSummary DTO."""
    is_staff_viewer = viewer_role in _SUGG_STAFF_ROLES

    if is_staff_viewer:
        author = getattr(s, "author", None)
        org = getattr(s, "author_organization", None)
        author_name = author.full_name if author else ""
        author_org_name = org.name if org else ""
    else:
        author_name = ""
        author_org_name = ""

    return SuggestionSummary(
        id=s.id,
        reference_number=s.reference_number,
        title=s.title,
        status=s.status,
        author_name=author_name,
        author_organization_name=author_org_name,
        vote_count=vote_count,
        comment_count=comment_count,
        viewer_has_voted=viewer_has_voted,
        last_activity_at=last_activity_at,
        created_at=s.created_at,
        updated_at=s.updated_at,
    )


def suggestion_comment_to_detail(
    c: SuggestionComment,
    *,
    viewer_role: str,
    viewer_user_id: UUID | None,
) -> SuggestionCommentDetail:
    """Map a SuggestionComment to a DTO with viewer-aware anonymization.

    Expects c pre-loaded with
    select_related("author", "author__organization").

    Four cases determine whether to show real author identity:
      1. Viewer is staff/admin (always sees everything)
      2. The comment is the viewer's own comment
      3. The comment author is operator staff/admin
      4. None of the above — anonymize as "Client Admin"
    """
    author = getattr(c, "author", None)
    is_staff_viewer = viewer_role in _SUGG_STAFF_ROLES
    is_own_comment = (
        viewer_user_id is not None
        and c.author_id is not None
        and c.author_id == viewer_user_id
    )
    author_is_operator_staff = (
        author is not None and author.role in _SUGG_STAFF_ROLES
    )

    show_real = is_staff_viewer or is_own_comment or author_is_operator_staff

    if show_real:
        if author is not None:
            author_name = author.full_name
            author_email = author.email
            author_role = author.role
            author_org_id = author.organization_id
            author_org = getattr(author, "organization", None)
            author_org_name = author_org.name if author_org else ""
        else:
            author_name = "Deleted User"
            author_email = ""
            author_role = ""
            author_org_id = None
            author_org_name = ""
        dto_author_id = c.author_id
    else:
        author_name = "Client Admin"
        author_email = ""
        author_role = "end_user"
        author_org_id = None
        author_org_name = ""
        dto_author_id = None

    # Defensive body redaction: soft-deleted comments expose their original
    # body ONLY to staff viewers (for moderation). For non-staff viewers the
    # mapper clears body/body_rendered structurally — even if Phase 4+
    # templates forget to render a tombstone, no deleted content leaks.
    if c.is_deleted and not is_staff_viewer:
        body = ""
        body_rendered = ""
    else:
        body = c.body
        body_rendered = c.body_rendered

    return SuggestionCommentDetail(
        id=c.id,
        suggestion_id=c.suggestion_id,
        author_id=dto_author_id,
        author_name=author_name,
        author_email=author_email,
        author_role=author_role,
        author_organization_id=author_org_id,
        author_organization_name=author_org_name,
        body=body,
        body_rendered=body_rendered,
        parent_id=c.parent_id,
        sequence_number=c.sequence_number,
        timeline_side=c.timeline_side,
        is_deleted=c.is_deleted,
        deleted_by_id=c.deleted_by_id,
        deleted_by_role=c.deleted_by_role,
        deleted_at=c.deleted_at,
        is_edited=getattr(c, "_has_versions", False),
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


def suggestion_vote_to_info(v: SuggestionVote) -> SuggestionVoteInfo:
    """Map a SuggestionVote ORM instance to a SuggestionVoteInfo DTO."""
    return SuggestionVoteInfo(
        id=v.id,
        suggestion_id=v.suggestion_id,
        user_id=v.user_id,
        created_at=v.created_at,
    )


def suggestion_event_to_detail(
    e: SuggestionEvent,
    *,
    actor_name: str = "",
) -> SuggestionEventDetail:
    """Map a SuggestionEvent ORM instance to a SuggestionEventDetail DTO."""
    return SuggestionEventDetail(
        id=e.id,
        suggestion_id=e.suggestion_id,
        actor_id=e.actor_id,
        actor_name=actor_name,
        action=e.action,
        old_value=e.old_value,
        new_value=e.new_value,
        metadata=e.metadata,
        created_at=e.created_at,
    )


def suggestion_attachment_to_info(a: SuggestionAttachment) -> SuggestionAttachmentInfo:
    """Map a SuggestionAttachment ORM instance to a DTO."""
    return SuggestionAttachmentInfo(
        id=a.id,
        suggestion_id=a.suggestion_id,
        uploaded_by_id=a.uploaded_by_id,
        filename=a.filename,
        content_type=a.content_type,
        supabase_key=a.supabase_key,
        size_bytes=a.size_bytes,
        created_at=a.created_at,
    )


def suggestion_comment_attachment_to_info(
    a: SuggestionCommentAttachment,
) -> SuggestionCommentAttachmentInfo:
    """Map a SuggestionCommentAttachment ORM instance to a DTO."""
    return SuggestionCommentAttachmentInfo(
        id=a.id,
        comment_id=a.comment_id,
        file_key=a.file_key,
        filename=a.filename,
        content_type=a.content_type,
        size_bytes=a.size_bytes,
        created_at=a.created_at,
    )
