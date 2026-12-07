import json
import logging
import math
from datetime import date as dt_date, datetime as dt_datetime, time as dt_time, timezone as dt_tz
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email as django_validate_email
from django.db import DatabaseError, transaction
from django.http import Http404, HttpResponse, HttpResponseBadRequest, HttpResponseForbidden, HttpResponseRedirect, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.core import signing
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django_ratelimit.decorators import ratelimit

from pydantic import ValidationError

from accounts.constants.roles import Role, STAFF_ROLES
from tickets.adapters.ai_triage import get_triage_adapter
from tickets.adapters.storage import StorageError, get_storage_adapter
from tickets.constants.assignment import MAX_ASSIGNEES_PER_TICKET
from tickets.constants.categories import CATEGORY_TREE, get_urgency_bounds
from tickets.constants.pathways import Pathway
from tickets.constants.urgency import URGENCY_ORDER, Urgency, urgency_rank
from tickets.constants.service_lines import ServiceLine
from tickets.constants.status import TicketStatus, get_valid_transitions
from tickets.forms import TicketIntakeForm
from tickets.repos import assignees_repo, attachments_repo, checklists_repo, comments_repo, custom_fields_repo, descriptions_repo, eventlog_repo, labels_repo, organizations_repo, participants_repo, tickets_repo
from tickets.repos import users_repo
from tickets.models import Ticket as TicketModel
from tickets.repos.errors import ConflictError, NotFoundError, StaleUpdateError, WriteFailedError
from tickets.services.classify import classify as classify_ticket
from tickets.services.comment_permissions import (
    can_delete_comment,
    can_edit_comment,
    can_edit_description,
    get_deleted_comment_visibility,
)
from tickets.services.comment_rendering import render_markdown
from tickets.services.mention_parser import extract_mention_ids
from tickets.services.due_date import compute_due_date_status
from tickets.services.sla import compute_sla_summary
from tickets.services.classify import make_classify_event
from tickets.services.create_ticket import create_ticket
from tickets.services.transition import make_transition_event
from tickets.services.transition import transition as validate_and_transition
from tickets.types.ai_triage_dto import AiTriageInput
from tickets.types.dto import ClassifyInput, CreateTicketInput, EventEntry, TransitionInput
from tickets.notification_dispatch import send_comment_notification, send_notification, send_triage_alert
from tickets.types.errors import (
    InvalidCategoryError,
    InvalidTransitionError,
    UnsupportedPathwayError,
)

logger = logging.getLogger(__name__)

# ── Magic-byte signatures for server-side MIME verification (S-1) ────
# Maps content_type → list of valid magic-byte prefixes.
# Types not listed here (text/plain, text/csv) have no reliable
# signature and are allowed through without a magic-byte check.
_MAGIC_BYTES: dict[str, list[bytes]] = {
    "image/jpeg": [b"\xff\xd8\xff"],
    "image/png": [b"\x89PNG"],
    "image/gif": [b"GIF87a", b"GIF89a"],
    "image/webp": [b"RIFF"],
    "application/pdf": [b"%PDF"],
    "application/zip": [b"PK\x03\x04", b"PK\x05\x06"],
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [
        b"PK\x03\x04", b"PK\x05\x06",
    ],
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [
        b"PK\x03\x04", b"PK\x05\x06",
    ],
}
_MAGIC_READ_SIZE = 8  # bytes to peek at


def check_magic_bytes(f, claimed_type: str) -> str | None:
    """
    Verify that the file's leading bytes match the claimed content type.

    Returns an error message string if the magic bytes do NOT match,
    or None if the check passes (or if no signature exists for this type).
    """
    signatures = _MAGIC_BYTES.get(claimed_type)
    if signatures is None:
        return None  # no signature to check (e.g. text/plain)

    header = f.read(_MAGIC_READ_SIZE)
    f.seek(0)

    if not any(header.startswith(sig) for sig in signatures):
        return (
            f"'{f.name}' content does not match its declared type "
            f"({claimed_type})."
        )
    return None


PATHWAY_META = {
    "issue": {
        "icon": "M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126z",
        "label": "Open a Ticket",
        "short_desc": "Something is broken or needs attention",
        "title_help": "Briefly describe what's wrong",
        "desc_help": "Include what you expected vs. what happened, steps to reproduce, and any error messages",
    },
    "request": {
        "icon": "M12 4.5v15m7.5-7.5h-15",
        "label": "Services",
        "short_desc": "I need something done or set up",
        "title_help": "What do you need?",
        "desc_help": "Describe what you need, who needs it, and any deadline or priority",
    },
    "question": {
        "icon": "M9.879 7.519c1.171-1.025 3.071-1.025 4.242 0 1.172 1.025 1.172 2.687 0 3.712-.203.179-.43.326-.67.442-.745.361-1.45.999-1.45 1.827v.75M21 12a9 9 0 11-18 0 9 9 0 0118 0zm-9 5.25h.008v.008H12v-.008z",
        "label": "Ask a Question",
        "short_desc": "How do I...? / I need guidance",
        "title_help": "What do you need help with?",
        "desc_help": "Describe your question and any context that would help us answer faster",
    },
    "suggestion": {
        "icon": "M12 18v-5.25m0 0a6.01 6.01 0 001.5-.189m-1.5.189a6.01 6.01 0 01-1.5-.189m3.75 7.478a12.06 12.06 0 01-4.5 0m3.75 2.383a14.406 14.406 0 01-3 0M14.25 18v-.192c0-.983.658-1.823 1.508-2.316a7.5 7.5 0 10-7.517 0c.85.493 1.509 1.333 1.509 2.316V18",
        "label": "Make a Suggestion",
        "short_desc": "Feature idea or improvement",
        "title_help": "What's your idea?",
        "desc_help": "Describe the improvement you'd like and why it would be valuable",
    },
}

_SERVICE_LINE_META = {
    "product": {
        "description": "Issues, questions, and suggestions about the product",
        "icon": "M17.25 6.75L22.5 12l-5.25 5.25m-10.5 0L1.5 12l5.25-5.25m7.5-3l-4.5 16.5",
    },
    "it_general": {
        "description": "IT services, infrastructure, and general technical support",
        "icon": "M5.25 14.25h13.5m-13.5 0a3 3 0 01-3-3m3 3a3 3 0 100 6h13.5a3 3 0 100-6m-16.5-3a3 3 0 013-3h13.5a3 3 0 013 3m-19.5 0a4.5 4.5 0 01.9-2.7L5.737 5.1a3.375 3.375 0 012.7-1.35h7.126c1.062 0 2.062.5 2.7 1.35l2.587 3.45a4.5 4.5 0 01.9 2.7m0 0a3 3 0 01-3 3m0 3h.008v.008h-.008v-.008zm0-6h.008v.008h-.008v-.008zm-3 6h.008v.008h-.008v-.008zm0-6h.008v.008h-.008v-.008z",
    },
}


def _uses_service_lines(user) -> bool:
    """Check if the user's org picks a service line first (SERVICE_LINE_ORG_SLUGS)."""
    return (
        user.organization_id is not None
        and user.organization is not None
        and user.organization.slug in settings.SERVICE_LINE_ORG_SLUGS
    )


def _get_logical_role(user) -> str:
    """Determine the logical role for deletion hierarchy: end_user/org_admin/staff/admin."""
    if user.role == "admin":
        return "admin"
    if user.role == "staff":
        return "staff"
    if user.is_org_admin:
        return "org_admin"
    return "end_user"


def _annotate_comment_permissions(timeline_items, user, ticket):
    """Annotate timeline comment entries with permission flags for edit/delete/visibility."""
    user_role = user.role
    user_id = user.id
    user_org_id = user.organization_id
    is_org_admin = user.is_org_admin
    logical_role = _get_logical_role(user)

    for entry in timeline_items:
        if entry["type"] != "comment":
            continue
        comment = entry["item"]

        if comment.is_deleted:
            visibility = get_deleted_comment_visibility(
                deleter_role=comment.deleted_by_role,
                viewer_role=user_role,
                is_viewer_org_admin=is_org_admin,
            )
            entry["deletion_visibility"] = visibility
            entry["can_edit"] = False
            entry["can_delete"] = False
            entry["delete_type"] = ""
        else:
            entry["deletion_visibility"] = ""
            entry["can_edit"] = can_edit_comment(
                editor_role=user_role,
                editor_id=user_id,
                editor_org_id=user_org_id,
                is_editor_org_admin=is_org_admin,
                comment_author_id=comment.author_id,
                comment_author_org_id=comment.author_org_id,
                comment_type=comment.comment_type,
                is_deleted=False,
            )
            allowed, delete_type = can_delete_comment(
                editor_role=user_role,
                editor_id=user_id,
                editor_org_id=user_org_id,
                is_editor_org_admin=is_org_admin,
                comment_author_id=comment.author_id,
                comment_author_org_id=comment.author_org_id,
                comment_type=comment.comment_type,
                is_deleted=False,
            )
            entry["can_delete"] = allowed
            entry["delete_type"] = delete_type

    return timeline_items


def _get_staff_organizations(*, exclude_org_id=None):
    """Fetch active organizations for staff on-behalf-of dropdown.

    Args:
        exclude_org_id: Optional org ID to exclude (e.g., user's own org for operator staff).
    """
    orgs = organizations_repo.list_organizations(active_only=True)
    if exclude_org_id:
        orgs = [o for o in orgs if o.id != exclude_org_id]
    return orgs


def _intake_context(request, form, pathway, meta, service_line):
    """Build shared template context for intake form renders."""
    ctx = {
        "form": form,
        "pathway": pathway,
        "meta": meta,
        "max_attachments": settings.MAX_ATTACHMENTS_PER_TICKET,
        "service_line": service_line,
    }
    if request.user.role in STAFF_ROLES:
        orgs = _get_staff_organizations(exclude_org_id=request.user.organization_id)
        ctx["organizations"] = orgs
        # Orgs that get the service_line selector in the on-behalf dropdown
        ctx["service_line_org_ids"] = [
            str(org.id) for org in orgs if org.slug in settings.SERVICE_LINE_ORG_SLUGS
        ]
    return ctx


@login_required
@require_http_methods(["GET"])
def ticket_list_view(request):
    user = request.user

    # Staff users are redirected to the dedicated staff queue
    if user.role in STAFF_ROLES:
        return redirect("staff_ticket_queue")

    PAGE_SIZE = 25
    page = request.GET.get("page", "1")
    page = max(1, int(page)) if page.isdigit() else 1
    search = request.GET.get("q", "").strip() or None
    ordering = request.GET.get("ordering", "-created_at")

    # Validate filter params against enum choices
    status_filter = request.GET.get("status", "").strip() or None
    if status_filter and status_filter not in {c[0] for c in TicketStatus.choices}:
        status_filter = None
    urgency_filter = request.GET.get("urgency", "").strip() or None
    if urgency_filter and urgency_filter not in {c[0] for c in Urgency.choices}:
        urgency_filter = None
    pathway_filter = request.GET.get("pathway", "").strip() or None
    if pathway_filter and pathway_filter not in {c[0] for c in Pathway.choices}:
        pathway_filter = None

    shared_kwargs = dict(
        user_id=user.id,
        user_email=user.email,
        organization_id=user.organization_id,
        is_org_admin=user.is_org_admin,
        status=status_filter,
        urgency=urgency_filter,
        pathway=pathway_filter,
        search=search,
        hide_resolved=user.hide_resolved,
        hide_cancelled=user.hide_cancelled,
    )

    total = tickets_repo.count_tickets_for_user(**shared_kwargs)
    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(page, total_pages)
    offset = (page - 1) * PAGE_SIZE

    tickets = tickets_repo.list_tickets_for_user(
        **shared_kwargs,
        ordering=ordering,
        limit=PAGE_SIZE,
        offset=offset,
        with_assignees=True,  # Phase 7: render Assignee column
    )

    # Get participant ticket IDs for CC badge display
    participant_ticket_ids = set(
        participants_repo.list_ticket_ids_as_participant(user_email=user.email)
    )

    # Unread counts for badge display
    ticket_ids = [t.id for t in tickets]
    unread_map = tickets_repo.get_unread_counts(ticket_ids, user.id)

    return render(request, "tickets/ticket_list.html", {
        "tickets": tickets,
        "participant_ticket_ids": participant_ticket_ids,
        "unread_map": unread_map,
        "current_page": page,
        "total_pages": total_pages,
        "has_previous": page > 1,
        "has_next": page < total_pages,
        "previous_page": page - 1,
        "next_page": page + 1,
        "search_query": request.GET.get("q", ""),
        "ordering": ordering,
        "status_filter": status_filter or "",
        "urgency_filter": urgency_filter or "",
        "pathway_filter": pathway_filter or "",
        "status_choices": TicketStatus.choices,
        "urgency_choices": Urgency.choices,
        "pathway_choices": Pathway.choices,
        "hide_resolved": user.hide_resolved,
        "hide_cancelled": user.hide_cancelled,
    })


@login_required
@require_http_methods(["GET"])
def service_line_select_view(request):
    """Service-line orgs only: choose Product Support or IT / General Support before pathways."""
    if not _uses_service_lines(request.user):
        return redirect("ticket_new")

    service_lines = [
        {
            "key": sl.value,
            "label": sl.label,
            "description": _SERVICE_LINE_META.get(sl.value, {}).get("description", ""),
            "icon": _SERVICE_LINE_META.get(sl.value, {}).get("icon", ""),
        }
        for sl in ServiceLine
    ]
    return render(request, "tickets/service_line_select.html", {"service_lines": service_lines})


@login_required
@require_http_methods(["GET"])
def pathway_select_view(request):
    service_line = request.GET.get("service_line", "")

    if _uses_service_lines(request.user) and service_line == "it_general":
        visible = ["issue", "request", "question"]
    elif _uses_service_lines(request.user) and service_line == "product":
        visible = ["issue", "question"]
    else:
        visible = ["issue", "question"]

    pathways = [
        {"key": key, **meta}
        for key, meta in PATHWAY_META.items()
        if key in visible
    ]
    return render(request, "tickets/pathway_select.html", {
        "pathways": pathways,
        "service_line": service_line,
    })


@login_required
@ratelimit(key="user", rate="10/h", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def ticket_intake_view(request, pathway):
    # Step 1: Validate pathway against Pathway enum → 404 if invalid
    valid_pathways = {p.value for p in Pathway}
    if pathway not in valid_pathways:
        raise Http404("Invalid pathway.")

    # Suggestion pathway removed in Phase 5 — use the Suggestion Board instead.
    if pathway == "suggestion":
        raise Http404("The suggestion pathway has been replaced by the Suggestion Board.")

    meta = PATHWAY_META.get(pathway, {})
    template = "tickets/intake_form.html"

    if request.method == "GET":
        service_line = request.GET.get("service_line", "")
        form = TicketIntakeForm()
        return render(request, template, _intake_context(request, form, pathway, meta, service_line))

    # POST flow
    form = TicketIntakeForm(request.POST)
    service_line = request.POST.get("service_line", "") or request.GET.get("service_line", "")
    valid_service_lines = {sl.value for sl in ServiceLine} | {""}
    if service_line not in valid_service_lines:
        service_line = ""

    # Step 2: Pre-validate files BEFORE creating ticket
    uploaded_files = request.FILES.getlist("attachments")
    file_errors = []
    if len(uploaded_files) > settings.MAX_ATTACHMENTS_PER_TICKET:
        file_errors.append(
            f"Maximum {settings.MAX_ATTACHMENTS_PER_TICKET} files allowed."
        )
    for f in uploaded_files:
        if f.size > settings.ATTACHMENTS_MAX_BYTES:
            file_errors.append(f"'{f.name}' exceeds the 25 MB size limit.")
        if f.content_type not in settings.ATTACHMENTS_ALLOWED_CONTENT_TYPES:
            file_errors.append(f"'{f.name}' has an unsupported file type ({f.content_type}).")
        else:
            magic_err = check_magic_bytes(f, f.content_type)
            if magic_err:
                file_errors.append(magic_err)

    # Step 3: Validate Django form (provides CSRF + basic field presence)
    if not form.is_valid() or file_errors:
        for err in file_errors:
            form.add_error(None, err)
        return render(request, template, _intake_context(request, form, pathway, meta, service_line))

    # On-behalf-of: staff can create tickets for a client organization
    effective_org_id = request.user.organization_id
    opened_on_behalf = False

    if request.user.role in STAFF_ROLES:
        raw_org_id = request.POST.get("on_behalf_org_id", "").strip()
        if raw_org_id:
            try:
                on_behalf_uuid = UUID(raw_org_id)
                org_dto = organizations_repo.get_organization(on_behalf_uuid)
                if not org_dto.is_active:
                    form.add_error(None, "Selected organization is not active.")
                    return render(request, template, _intake_context(request, form, pathway, meta, service_line))
                effective_org_id = on_behalf_uuid
                opened_on_behalf = True
            except (ValueError, NotFoundError):
                form.add_error(None, "Invalid organization selected.")
                return render(request, template, _intake_context(request, form, pathway, meta, service_line))

    # Enforce: it_general is only valid for orgs in SERVICE_LINE_ORG_SLUGS
    if service_line == "it_general":
        try:
            eff_org = organizations_repo.get_organization(effective_org_id)
            if eff_org.slug not in settings.SERVICE_LINE_ORG_SLUGS:
                service_line = ""
        except NotFoundError:
            service_line = ""

    # Step 4: Build CreateTicketInput DTO (Pydantic validates min/max length, strips, etc.)
    try:
        dto_input = CreateTicketInput(
            title=form.cleaned_data["title"],
            description=form.cleaned_data["description"],
            pathway=pathway,
            requester_id=request.user.id,
            organization_id=effective_org_id,
            opened_on_behalf=opened_on_behalf,
            service_line=service_line,
            affected_person=form.cleaned_data["affected_person"],
            desired_outcome=form.cleaned_data["desired_outcome"],
            already_tried=form.cleaned_data["already_tried"],
            impact_scope=form.cleaned_data["impact_scope"],
            source_url=form.cleaned_data.get("source_url", ""),
        )
    except ValidationError as e:
        # Map Pydantic field errors to Django form errors
        for error in e.errors():
            field = error["loc"][0] if error["loc"] else None
            field = field if field in form.fields else None
            form.add_error(field, error["msg"])
        return render(request, template, _intake_context(request, form, pathway, meta, service_line))

    # Step 5: Call pure service → TicketDraft
    try:
        draft = create_ticket(dto_input)
    except UnsupportedPathwayError:
        return HttpResponseBadRequest("Invalid pathway.")

    # Step 6: Persist via repo → TicketDetail
    # ⚠️ tickets_repo.create_ticket() already creates an EventLog entry.
    # DO NOT also call eventlog_repo.log_event() — that would create a duplicate.
    try:
        ticket = tickets_repo.create_ticket(draft, actor_id=request.user.id)
    except (WriteFailedError, DatabaseError):
        logger.exception("Failed to persist ticket for user %s", request.user.id)
        form.add_error(None, "An unexpected error occurred. Please try again.")
        return render(request, template, _intake_context(request, form, pathway, meta, service_line))

    # Step 7: File uploads (storage adapter + attachments_repo)
    if uploaded_files:
        storage = get_storage_adapter()
        for f in uploaded_files:
            try:
                key = storage.upload(
                    f.read(),
                    key_hint=f.name,
                    content_type=f.content_type,
                )
                attachments_repo.create_attachment(
                    ticket_id=ticket.id,
                    uploaded_by_id=request.user.id,
                    filename=f.name,
                    content_type=f.content_type,
                    supabase_key=key,
                    size_bytes=f.size,
                )
            except StorageError:
                logger.warning(
                    "Failed to upload '%s' for ticket TK-%08d",
                    f.name, ticket.reference_number,
                    exc_info=True,
                )
                messages.warning(
                    request,
                    f"File '{f.name}' could not be uploaded. Your ticket was still created."
                )

    # Step 8: Parse and save participant emails
    raw_emails = form.cleaned_data.get("participant_emails", "")
    if raw_emails:
        seen = set()
        for email_str in raw_emails.split(",")[:50]:
            email_str = email_str.strip().lower()
            if not email_str or email_str in seen:
                continue
            seen.add(email_str)
            try:
                django_validate_email(email_str)
            except DjangoValidationError:
                logger.debug("Skipping invalid participant email: %s", email_str)
                continue
            try:
                participants_repo.add_participant(
                    ticket_id=ticket.id,
                    email=email_str,
                    added_by_id=request.user.id,
                )
            except ConflictError:
                pass

    # Step 9a: Auto-CC org admins on on-behalf tickets if no client member CC'd
    if opened_on_behalf and effective_org_id is not None:
        existing_participants = participants_repo.list_participants(ticket.id)
        has_client_participant = any(
            p.user_role not in ("staff", "admin") for p in existing_participants
        )
        if not has_client_participant:
            org_admins = users_repo.list_org_admins(effective_org_id)
            for oa in org_admins:
                try:
                    participants_repo.add_participant(
                        ticket_id=ticket.id,
                        email=oa.email,
                        user_id=oa.id,
                        added_by_id=request.user.id,
                    )
                except ConflictError:
                    pass

    # Step 9b: AI triage (real OpenAI provider when configured)
    org_context = ""
    if ticket.organization_id:
        try:
            _org = organizations_repo.get_organization(ticket.organization_id)
            org_context = _org.client_profile or ""
        except NotFoundError:
            pass
    try:
        triage_adapter = get_triage_adapter()
        triage_input = AiTriageInput(
            ticket_id=ticket.id,
            title=ticket.title,
            description=ticket.description,
            pathway=ticket.pathway,
            impact_scope=ticket.impact_scope or "unknown",
            organization_context=org_context,
        )
        triage_result = triage_adapter.analyze(triage_input)
        if triage_result is not None:
            tickets_repo.update_ticket(
                ticket.id,
                {"ai_triage": triage_result.model_dump(mode="json")},
            )
    except Exception:
        if settings.DEBUG:
            raise
        logger.exception(
            "AI triage failed for ticket TK-%08d",
            ticket.reference_number,
        )

    # Step 10: Send notifications
    send_notification(event_type="ticket_created", ticket=ticket)
    if opened_on_behalf:
        send_notification(event_type="on_behalf_created", ticket=ticket)
    send_triage_alert(ticket=ticket, kind="new")

    # Step 11: Success message
    messages.success(request, f"Ticket TK-{ticket.reference_number:08d} created successfully.")

    # Step 12: Redirect to success page
    logger.info("Ticket TK-%08d created by user %s", ticket.reference_number, request.user.id)
    return redirect("ticket_success", ref=ticket.reference_number)


@login_required
@require_http_methods(["GET"])
def ticket_success_view(request, ref):
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    # Access control: only the requester can see their own success page.
    # Return 404 for both not-found and not-owned — no information leak.
    if ticket.requester_id != request.user.id:
        raise Http404

    return render(request, "tickets/ticket_success.html", {"ticket": ticket})


TICKET_VIEW_COOKIE = "ts_ticket_view"
TICKET_VIEW_COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # 1 year


@login_required
@require_GET
def staff_tickets_redirect_view(request):
    """Redirect to the user's preferred ticket view (board or table)."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    pref = request.COOKIES.get(TICKET_VIEW_COOKIE, "table")
    if pref == "board":
        return redirect("kanban_board")
    return redirect("staff_ticket_queue")


@login_required
@require_http_methods(["GET"])
def staff_ticket_queue_view(request):
    """Staff queue -- shows ALL tickets across all organizations."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()

    PAGE_SIZE = 25
    page = request.GET.get("page", "1")
    page = max(1, int(page)) if page.isdigit() else 1
    search = request.GET.get("q", "").strip() or None
    ordering = request.GET.get("ordering", "-created_at")

    # Validate filter params against enum choices
    status_filter = request.GET.get("status", "").strip() or None
    if status_filter and status_filter not in {c[0] for c in TicketStatus.choices}:
        status_filter = None
    urgency_filter = request.GET.get("urgency", "").strip() or None
    if urgency_filter and urgency_filter not in {c[0] for c in Urgency.choices}:
        urgency_filter = None
    pathway_filter = request.GET.get("pathway", "").strip() or None
    if pathway_filter and pathway_filter not in {c[0] for c in Pathway.choices}:
        pathway_filter = None

    shared_kwargs = dict(
        status=status_filter,
        urgency=urgency_filter,
        pathway=pathway_filter,
        search=search,
        hide_resolved=request.user.hide_resolved,
        hide_cancelled=request.user.hide_cancelled,
    )

    total = tickets_repo.count_tickets(**shared_kwargs)
    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(page, total_pages)
    offset = (page - 1) * PAGE_SIZE

    tickets = tickets_repo.list_tickets(
        **shared_kwargs,
        ordering=ordering,
        limit=PAGE_SIZE,
        offset=offset,
        with_assignees=True,  # Phase 7: render Assignee column on staff queue
    )

    now = timezone.now()
    sla_map = {}
    for t in tickets:
        sla_map[t.id] = compute_sla_summary(
            urgency=t.urgency,
            created_at=t.created_at,
            triaged_at=t.triaged_at,
            resolved_at=t.resolved_at,
            status=t.status,
            now=now,
        )

    # Unread counts and last activity for badge/column display
    ticket_ids = [t.id for t in tickets]
    unread_map = tickets_repo.get_unread_counts(ticket_ids, request.user.id)
    last_activity_map = tickets_repo.get_last_activity_map(ticket_ids)
    labels_map = labels_repo.get_ticket_labels_map(ticket_ids)

    response = render(request, "tickets/staff_queue.html", {
        "tickets": tickets,
        "sla_map": sla_map,
        "unread_map": unread_map,
        "last_activity_map": last_activity_map,
        "labels_map": labels_map,
        "current_page": page,
        "total_pages": total_pages,
        "has_previous": page > 1,
        "has_next": page < total_pages,
        "previous_page": page - 1,
        "next_page": page + 1,
        "search_query": request.GET.get("q", ""),
        "ordering": ordering,
        "status_filter": status_filter or "",
        "urgency_filter": urgency_filter or "",
        "pathway_filter": pathway_filter or "",
        "status_choices": TicketStatus.choices,
        "urgency_choices": Urgency.choices,
        "pathway_choices": Pathway.choices,
        "hide_resolved": request.user.hide_resolved,
        "hide_cancelled": request.user.hide_cancelled,
    })
    response.set_cookie(
        TICKET_VIEW_COOKIE, "table",
        max_age=TICKET_VIEW_COOKIE_MAX_AGE, httponly=True, samesite="Lax",
    )
    return response


@login_required
@require_http_methods(["GET"])
def ticket_detail_view(request, ref):
    """Ticket detail -- accessible by owner and staff roles."""
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    is_staff = request.user.role in STAFF_ROLES
    is_owner = ticket.requester_id == request.user.id
    is_org_admin_for_ticket = (
        request.user.is_org_admin
        and request.user.organization_id is not None
        and ticket.organization_id == request.user.organization_id
    )

    if not is_staff and not is_owner and not is_org_admin_for_ticket:
        # Check participant access as last resort (DB query)
        is_participant_access = participants_repo.is_participant(
            ticket_id=ticket.id,
            user_email=request.user.email,
        )
        if not is_participant_access:
            raise Http404

    events = eventlog_repo.list_events(ticket.id)
    attachments = attachments_repo.list_attachments(ticket.id)
    participants = participants_repo.list_participants(ticket.id)

    # Read/unread tracking: get last_viewed_at BEFORE updating it
    last_viewed_at = participants_repo.get_last_viewed_at(
        ticket_id=ticket.id, user_id=request.user.id,
        user_email=request.user.email,
    )

    # Stacktrace access: only specific users see stacktrace comments
    is_stacktrace_user = request.user.email in settings.STACKTRACE_ALLOWED_EMAILS

    # Comment search
    comment_search = request.GET.get("comment_search", "").strip() or None

    # Fetch comments (staff see internal notes too)
    ticket_comments = comments_repo.list_comments(
        ticket.id, include_internal=is_staff, include_stacktrace=is_stacktrace_user,
        search=comment_search,
    )

    # Build unified timeline: interleave events + comments by created_at
    timeline_items = []
    if not comment_search:
        # Only show events when not searching comments
        # Filter out comment_added events — redundant with the comments themselves
        for event in events:
            if event.action == "comment_added":
                continue
            timeline_items.append({
                "type": "event",
                "item": event,
                "created_at": event.created_at,
            })
    for comment in ticket_comments:
        timeline_items.append({
            "type": "comment",
            "item": comment,
            "created_at": comment.created_at,
        })
    timeline_items.sort(key=lambda x: x["created_at"], reverse=True)

    # Annotate unread divider position and blue dot flags
    # With newest-first order, the divider goes AFTER the last unread comment
    # (i.e. between the oldest unread and the newest read).
    unread_count = 0
    if last_viewed_at:
        last_unread_idx = None
        for idx, item in enumerate(timeline_items):
            if item["type"] == "comment" and item["created_at"] > last_viewed_at:
                unread_count += 1
                item["is_unread"] = True
                last_unread_idx = idx
            else:
                item["is_unread"] = False
            item["show_unread_divider"] = False
        if last_unread_idx is not None:
            timeline_items[last_unread_idx]["show_unread_divider"] = True
    else:
        for item in timeline_items:
            item["is_unread"] = False
            item["show_unread_divider"] = False

    # Compute SLA summary for staff
    sla_summary = None
    if is_staff:
        now = timezone.now()
        sla_summary = compute_sla_summary(
            urgency=ticket.urgency,
            created_at=ticket.created_at,
            triaged_at=ticket.triaged_at,
            resolved_at=ticket.resolved_at,
            status=ticket.status,
            now=now,
        )

    # Build action context for staff
    ai_triage = None
    if is_staff:
        valid_transitions = get_valid_transitions(TicketStatus(ticket.status))
        staff_users = users_repo.list_staff_users()
        # Build simplified category tree JSON for Alpine.js subcategory cascade
        category_tree_json = json.dumps({
            cat_key: {
                "label": cat_data["label"],
                "subcategories": [
                    {"key": sub_key, "label": sub_data["label"]}
                    for sub_key, sub_data in cat_data.get("subcategories", {}).items()
                ],
            }
            for cat_key, cat_data in CATEGORY_TREE.items()
        })
        # Parse ai_triage JSON for template display
        ai_triage = ticket.ai_triage if isinstance(ticket.ai_triage, dict) else None
        if ai_triage and "classification" in ai_triage:
            cat_key = ai_triage["classification"].get("category", "")
            sub_key = ai_triage["classification"].get("subcategory", "")
            cat_data = CATEGORY_TREE.get(cat_key, {})
            ai_triage["category_label"] = cat_data.get("label", cat_key)
            sub_data = cat_data.get("subcategories", {}).get(sub_key, {})
            ai_triage["subcategory_label"] = sub_data.get("label", sub_key)
    else:
        valid_transitions = {}
        staff_users = []
        category_tree_json = "{}"

    # Compute thread context for connector lines
    # thread_root_ids: set of root comment IDs that have replies
    # thread_color_map: maps root_id -> color name for drawing lines
    _THREAD_COLORS = ["violet", "emerald", "amber", "cyan"]
    thread_root_ids = set()
    for comment in ticket_comments:
        # Use computed thread_root_id from DTO (walks to actual root)
        # Only add when comment IS a reply (has parent_id) so standalone
        # root comments without replies don't get a "See Thread" link.
        if comment.parent_id is not None and comment.thread_root_id is not None:
            thread_root_ids.add(str(comment.thread_root_id))
    thread_color_map = {}
    for i, root_id in enumerate(sorted(thread_root_ids)):
        thread_color_map[root_id] = _THREAD_COLORS[i] if i < len(_THREAD_COLORS) else None

    # Annotate comments with edit/delete permissions
    _annotate_comment_permissions(timeline_items, request.user, ticket)

    # Description edit permission and version history
    user_can_edit_description = can_edit_description(
        editor_role=request.user.role,
        editor_id=request.user.id,
        requester_id=ticket.requester_id,
    )
    description_has_versions = descriptions_repo.has_versions(ticket.id)

    # Fetch comment attachments and build per-comment map + all-attachments list
    comment_attachments_list = comments_repo.list_all_ticket_comment_attachments(
        ticket.id, include_internal=is_staff, include_stacktrace=is_stacktrace_user,
    )
    comment_attachments_map = {}
    for ca in comment_attachments_list:
        key = str(ca.comment_id)
        comment_attachments_map.setdefault(key, []).append(ca)

    # Build merged "all attachments" list (ticket attachments + comment attachments)
    storage = get_storage_adapter()
    all_attachments = []
    for a in attachments:
        try:
            signed_url = storage.get_signed_url(a.supabase_key)
        except Exception:
            if settings.DEBUG:
                raise
            logger.exception("Failed to generate signed URL for attachment %s", a.supabase_key)
            signed_url = ""
        all_attachments.append({
            "filename": a.filename,
            "content_type": a.content_type,
            "size_bytes": a.size_bytes,
            "created_at": a.created_at,
            "author_name": "",
            "is_internal": False,
            "download_url": signed_url,
            "source": "ticket",
        })
    for ca in comment_attachments_list:
        all_attachments.append({
            "filename": ca.filename,
            "content_type": ca.content_type,
            "size_bytes": ca.size_bytes,
            "created_at": ca.created_at,
            "author_name": ca.comment_author_name,
            "is_internal": ca.comment_type == "internal",
            "download_url": "",
            "comment_id": str(ca.comment_id),
            "attachment_id": str(ca.id),
            "source": "comment",
        })
    all_attachments.sort(key=lambda x: x["created_at"])

    # Fetch checklists for staff
    checklists = checklists_repo.list_checklists(ticket.id) if is_staff else []

    # Fetch labels for this ticket + all available labels for the assign dropdown
    ticket_labels = labels_repo.list_ticket_labels(ticket.id) if is_staff else []
    all_labels = labels_repo.list_labels() if is_staff else []
    # Compute assigned label IDs for easy "already assigned" check in template
    ticket_label_ids = {str(lbl.id) for lbl in ticket_labels}

    # Due date status (pure computation)
    due_date_status = None
    if ticket.due_date:
        due_date_status = compute_due_date_status(
            due_date=ticket.due_date,
            resolved_at=ticket.resolved_at,
            status=ticket.status,
            now=now if is_staff and sla_summary else timezone.now(),
        )

    # Custom field values + definitions for staff
    ticket_custom_values = custom_fields_repo.get_ticket_values(ticket.id) if is_staff else []
    all_custom_fields = custom_fields_repo.list_fields() if is_staff else []

    # Detect client comment after resolution (staff-only amber alert)
    client_responded_after_resolution = False
    if is_staff and ticket.status == "resolved":
        cutoff_at = ticket.resolved_at
        if cutoff_at:
            for c in ticket_comments:
                if c.created_at > cutoff_at and c.author_role not in ("staff", "admin"):
                    client_responded_after_resolution = True
                    break

    # operator-internal ticket side selection
    is_operator_internal = ticket.organization_slug in settings.STAFF_ORG_SLUGS

    # Compute default timeline side for operator-internal tickets
    default_timeline_side = "left"
    if is_operator_internal:
        if request.user.id == ticket.requester_id:
            default_timeline_side = "right"  # opener = Stakeholder
        elif ticket.assignee_id and request.user.id == ticket.assignee_id:
            default_timeline_side = "left"  # assignee = Tech Team
        else:
            last_side = comments_repo.get_last_timeline_side(ticket.id, request.user.id)
            if last_side:
                default_timeline_side = last_side

    response = render(request, "tickets/ticket_detail.html", {
        "ticket": ticket,
        "events": events,
        "attachments": attachments,
        "participants": participants,
        "timeline_items": timeline_items,
        "is_staff": is_staff,
        "is_org_admin_for_ticket": is_org_admin_for_ticket,
        "is_thread_view": False,
        "thread_root_ids": thread_root_ids,
        "thread_color_map": thread_color_map,
        "valid_transitions": valid_transitions,
        "staff_users": staff_users,
        "category_tree": CATEGORY_TREE,
        "category_tree_json": category_tree_json,
        "category_choices": [("", "Select category")] + [(k, v.get("label", k)) for k, v in CATEGORY_TREE.items()],
        "urgency_choices": Urgency.choices,
        "ai_triage": ai_triage,
        # Phase 7 — multi-assign picker context
        "available_assignees": [u for u in staff_users if u.id not in {a.user_id for a in ticket.assignees}],
        "max_assignees": MAX_ASSIGNEES_PER_TICKET,
        "sla_summary": sla_summary,
        "ticket_updated_at": ticket.updated_at.isoformat() if ticket.updated_at else "",
        "can_edit_description": user_can_edit_description,
        "description_has_versions": description_has_versions,
        "comment_attachments_map": comment_attachments_map,
        "all_attachments": all_attachments,
        "all_attachments_count": len(all_attachments),
        "last_viewed_at": last_viewed_at,
        "unread_count": unread_count,
        "comment_search": comment_search or "",
        "comment_search_count": len(ticket_comments) if comment_search else 0,
        "client_responded_after_resolution": client_responded_after_resolution,
        "is_operator_internal": is_operator_internal,
        "default_timeline_side": default_timeline_side,
        "checklists": checklists,
        "ticket_labels": ticket_labels,
        "all_labels": all_labels,
        "ticket_label_ids": ticket_label_ids,
        "due_date_status": due_date_status,
        "ticket_custom_values": ticket_custom_values,
        "all_custom_fields": all_custom_fields,
        "pathway_choices": Pathway.choices,
        "can_cancel_ticket": is_owner or is_org_admin_for_ticket,
        "is_stacktrace_user": is_stacktrace_user,
    })

    # Update last_viewed_at AFTER rendering (so the current page view
    # correctly shows unread dividers based on the previous visit)
    participants_repo.update_last_viewed(
        ticket_id=ticket.id, user_id=request.user.id,
        user_email=request.user.email,
    )

    return response


@login_required
@require_GET
def ticket_poll_comments_view(request, ref):
    """HTMX polling endpoint: return new comment count as an HTML banner fragment.

    Checks for comments created after the user's last_viewed_at (which was
    set when they loaded the page). Returns an empty 204 if no new comments.
    """
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    is_staff = request.user.role in STAFF_ROLES
    last_viewed_at = participants_repo.get_last_viewed_at(
        ticket_id=ticket.id, user_id=request.user.id,
        user_email=request.user.email,
    )
    if not last_viewed_at:
        return HttpResponse(status=204)

    is_stacktrace_user = request.user.email in settings.STACKTRACE_ALLOWED_EMAILS
    new_count = comments_repo.count_comments_since(
        ticket.id, since=last_viewed_at, include_internal=is_staff,
        include_stacktrace=is_stacktrace_user,
    )
    if new_count == 0:
        return HttpResponse(status=204)

    html = (
        '<div class="mb-4 px-4 py-3 rounded-xl bg-blue-500/10 border border-blue-500/20'
        ' flex items-center justify-between" role="status" aria-live="polite">'
        f'<span class="text-sm text-blue-300">{new_count} new comment'
        f'{"s" if new_count != 1 else ""} since your last visit</span>'
        f'<a href="{request.path}" class="text-sm text-blue-400 hover:text-blue-300'
        ' transition-colors font-medium">Click to load</a>'
        '</div>'
    )
    return HttpResponse(html, content_type="text/html")


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["POST"])
def ticket_transition_view(request, ref):
    """Execute a status transition on a ticket."""
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    action = request.POST.get("action", "")
    if not action:
        messages.error(request, "No action specified.")
        return redirect("ticket_detail", ref=ref)

    # Permission: "cancel" is allowed for requester, org admins, and staff.
    # All other actions are staff-only.
    if action == "cancel":
        is_requester = request.user.id == ticket.requester_id
        is_same_org_admin = (
            request.user.is_org_admin
            and request.user.organization_id is not None
            and request.user.organization_id == ticket.organization_id
        )
        if not (is_requester or is_same_org_admin or request.user.role in STAFF_ROLES):
            return HttpResponseForbidden()
    else:
        if request.user.role not in STAFF_ROLES:
            return HttpResponseForbidden()

    # Parse optimistic lock timestamp
    raw_ts = request.POST.get("ticket_updated_at", "")
    expected_updated_at = None
    if raw_ts:
        try:
            expected_updated_at = dt_datetime.fromisoformat(raw_ts)
        except ValueError:
            pass

    try:
        result = validate_and_transition(
            TransitionInput(current_status=ticket.status, action=action),
            category=ticket.category,
            assignee_id=ticket.assignee_id,
        )
    except InvalidTransitionError as e:
        messages.error(request, f"Cannot {action}: {e.message}")
        return redirect("ticket_detail", ref=ref)

    # Build changes: status + relevant timestamps
    now = timezone.now()
    changes = {"status": result.new_status}
    if action == "triage":
        changes["triaged_at"] = now
    elif action == "start":
        changes["started_at"] = now
    elif action == "resolve":
        changes["resolved_at"] = now
        changes["resolution_type"] = "completed"
    elif action == "cancel":
        changes["resolved_at"] = now
        changes["resolution_type"] = "cancelled"
    elif action == "reopen":
        # Timestamps reflect first occurrence of each lifecycle stage.
        # Reopened tickets retain historical timestamps (triaged_at, started_at).
        # This is intentional — reporting (M9) will account for reopen cycles.
        changes["resolved_at"] = None
        changes["resolution_type"] = ""

    try:
        updated_ticket = tickets_repo.update_ticket(ticket.id, changes, expected_updated_at=expected_updated_at)
    except StaleUpdateError:
        messages.error(request, "This ticket was modified by another user. Please refresh and try again.")
        return redirect("ticket_detail", ref=ref)
    event = make_transition_event(result)
    eventlog_repo.log_event(ticket_id=ticket.id, event=event, actor_id=request.user.id)

    # Resolution note: optional centered "Resolution Summary" comment
    if action == "resolve":
        resolution_note = request.POST.get("resolution_note", "").strip()
        if resolution_note:
            body_rendered = render_markdown(resolution_note)
            comments_repo.create_comment(
                ticket_id=ticket.id,
                author_id=request.user.id,
                body=resolution_note,
                body_rendered=body_rendered,
                comment_type="resolution",
            )
            eventlog_repo.log_event(
                ticket_id=ticket.id,
                event=EventEntry(action="resolution_note_added", new_value="resolution"),
                actor_id=request.user.id,
            )

    # Send notification based on new status
    # Cancellations use status_changed (not ticket_resolved) for clarity
    if action == "cancel":
        _notif_event = "status_changed"
    else:
        _event_map = {"resolved": "ticket_resolved"}
        _notif_event = _event_map.get(result.new_status, "status_changed")
    send_notification(
        event_type=_notif_event,
        ticket=updated_ticket,
        old_status=result.old_status,
        new_status=result.new_status,
    )
    if action == "reopen":
        send_triage_alert(ticket=updated_ticket, kind="reopened")

    logger.info("Ticket TK-%08d transitioned %s -> %s by %s",
                ref, result.old_status, result.new_status, request.user.email)
    if action == "cancel":
        messages.success(request, "Ticket has been cancelled.")
    else:
        messages.success(request, f"Ticket transitioned to {TicketStatus(result.new_status).label}.")
    next_url = request.POST.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return HttpResponseRedirect(next_url)
    return redirect("ticket_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["POST"])
def ticket_assign_view(request, ref):
    """Assign / unassign a ticket — multi-assignee aware .

    POST shape:
      action=add, user_id=<uuid>      → add assignee
      action=remove, user_id=<uuid>   → remove assignee
      action=replace, user_id=<uuid>  → remove all then add this one
      user_id=<uuid> with NO action   → legacy (kanban card actions) → treat as replace
      assignee_id="" with NO action   → legacy detail form "Unassigned" → remove_all
      No fields at all                → panel-render fallback (HTMX swap target)

    Auto-transitions triaged → in_progress on add/replace when count >= 1.
    """
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    # Block assignment on NEW tickets — must be classified first
    if ticket.status == "new":
        messages.error(request, "Classify this ticket before assigning staff.")
        return redirect("ticket_detail", ref=ref)

    # Optimistic locking — preserve legacy stale-timestamp UX (test_assign_with_stale_timestamp_shows_error).
    raw_ts = request.POST.get("ticket_updated_at", "")
    if raw_ts:
        try:
            expected_updated_at = dt_datetime.fromisoformat(raw_ts)
        except ValueError:
            expected_updated_at = None
        else:
            if ticket.updated_at and expected_updated_at != ticket.updated_at:
                messages.error(
                    request,
                    "This ticket was modified by another user. Please refresh and try again.",
                )
                return redirect("ticket_detail", ref=ref)

    # Parse action + user_id (with legacy compatibility)
    action = request.POST.get("action", "").strip()
    has_user_id_field = "user_id" in request.POST or "assignee_id" in request.POST
    user_id_str = (request.POST.get("user_id") or request.POST.get("assignee_id") or "").strip()

    # Panel-render fallback (HTMX swap target — no fields submitted).
    if not action and not has_user_id_field:
        return HttpResponse("", status=200)  # Phase 7 will render _assignee_picker.html

    # Legacy POST shape: blank assignee_id field (detail form "Unassigned") → remove_all.
    if not action:
        if user_id_str:
            action = "replace"
        else:
            action = "remove_all"

    user_id: UUID | None = None
    staff_users = users_repo.list_staff_users()
    if user_id_str:
        try:
            user_id = UUID(user_id_str)
        except ValueError:
            messages.error(request, "Invalid assignee.")
            return redirect("ticket_detail", ref=ref)
        # Staff verification only for add/replace (skip on remove for offboarded-user cleanup).
        if action in ("add", "replace"):
            if not any(su.id == user_id for su in staff_users):
                messages.error(request, "Selected user is not a staff member.")
                return redirect("ticket_detail", ref=ref)

    # Dispatch — atomic + select_for_update on Ticket (per spec §8.5 race-window mitigation)
    transition_result = None
    event_action = None
    try:
        with transaction.atomic():
            locked = TicketModel.objects.select_for_update().filter(pk=ticket.id).first()
            if locked is None:
                raise Http404
            if action == "add":
                assignees_repo.add_assignee(
                    ticket_id=ticket.id, user_id=user_id, assigned_by_id=request.user.id,
                )
                event_action = "assigned"
            elif action == "remove":
                assignees_repo.remove_assignee(ticket_id=ticket.id, user_id=user_id)
                event_action = "unassigned"
            elif action == "replace":
                for a in assignees_repo.list_assignees(ticket.id):
                    assignees_repo.remove_assignee(ticket_id=ticket.id, user_id=a.user_id)
                assignees_repo.add_assignee(
                    ticket_id=ticket.id, user_id=user_id, assigned_by_id=request.user.id,
                )
                event_action = "assigned"
            elif action == "remove_all":
                for a in assignees_repo.list_assignees(ticket.id):
                    assignees_repo.remove_assignee(ticket_id=ticket.id, user_id=a.user_id)
                # Belt-and-suspenders: clear cache directly when junction was already empty
                # (legacy cache-only tickets pre-Phase-4 backfill, or test fixtures that bypass assignees_repo).
                TicketModel.objects.filter(pk=ticket.id).update(assignee_id=None)
                event_action = "unassigned"
            else:
                messages.error(request, "Invalid assignment action.")
                return redirect("ticket_detail", ref=ref)

            # Auto-transition triaged → in_progress only on add/replace (NOT on remove).
            current_count = assignees_repo.count_assignees(ticket.id)
            if action in ("add", "replace") and current_count >= 1 and ticket.status == "triaged":
                try:
                    transition_result = validate_and_transition(
                        TransitionInput(current_status=ticket.status, action="start"),
                        category=ticket.category,
                        assignee_id=user_id,
                    )
                    tickets_repo.update_ticket(
                        ticket.id,
                        {"status": transition_result.new_status, "started_at": timezone.now()},
                    )
                except InvalidTransitionError:
                    transition_result = None
    except ValueError as exc:
        # Cap exceeded
        if request.headers.get("HX-Request") == "true":
            return HttpResponse(str(exc), status=409, content_type="text/plain")
        messages.error(request, str(exc))
        return redirect("ticket_detail", ref=ref)
    except (ConflictError, NotFoundError) as exc:
        messages.error(request, str(exc))
        return redirect("ticket_detail", ref=ref)

    # Resolve human-readable name for event log
    if user_id is not None:
        _assignee_name = next(
            (su.full_name for su in staff_users if su.id == user_id),
            str(user_id),
        )
    else:
        _assignee_name = "unassigned"
    new_value = "unassigned" if event_action == "unassigned" else _assignee_name
    event = EventEntry(
        action=event_action,
        old_value="",
        new_value=new_value,
        metadata={"user_id": str(user_id) if user_id else None, "action": action},
    )
    eventlog_repo.log_event(ticket_id=ticket.id, event=event, actor_id=request.user.id)

    if transition_result is not None:
        transition_event = make_transition_event(transition_result)
        eventlog_repo.log_event(ticket_id=ticket.id, event=transition_event, actor_id=request.user.id)

    # Notifications — fan out via send_notification (notification_dispatch handles fan-out internally per Phase 6 §1.3).
    # Auto-transition status_changed notification is intentionally NOT sent here (matches legacy view) — the EventLog
    # entry above is the system-of-record; downstream notification routing for the auto-transition is unchanged.
    updated_ticket = tickets_repo.get_ticket(ticket.id)
    if action in ("add", "replace") and user_id is not None:
        send_notification(
            event_type="ticket_assigned",
            ticket=updated_ticket,
            assignee_id=user_id,
            assignee_name=_assignee_name,
        )

    logger.info(
        "Ticket TK-%08d %s by %s (action=%s, user=%s)",
        ref, event_action, request.user.email, action, user_id or "all",
    )

    if request.headers.get("HX-Request") == "true":
        # Phase 6: minimal HTMX response. Phase 7 will render _assignee_picker.html.
        return HttpResponse("", status=200)
    messages.success(request, "Ticket assignment updated.")
    next_url = request.POST.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return HttpResponseRedirect(next_url)
    return redirect("ticket_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["POST"])
def ticket_classify_view(request, ref):
    """Classify a ticket (set category, subcategory, urgency)."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    # Admin-only for reclassification after triage
    if ticket.category and request.user.role != Role.ADMIN:
        messages.error(request, "Only admins can reclassify tickets after triage.")
        return redirect("ticket_detail", ref=ref)

    category = request.POST.get("category", "").strip()
    subcategory = request.POST.get("subcategory", "").strip()
    urgency_override = request.POST.get("urgency", "").strip()

    # Parse optimistic lock timestamp
    raw_ts = request.POST.get("ticket_updated_at", "")
    expected_updated_at = None
    if raw_ts:
        try:
            expected_updated_at = dt_datetime.fromisoformat(raw_ts)
        except ValueError:
            pass

    if not category or not subcategory:
        messages.error(request, "Category and subcategory are required.")
        return redirect("ticket_detail", ref=ref)

    try:
        result = classify_ticket(ClassifyInput(
            category=category, subcategory=subcategory,
        ))
    except InvalidCategoryError as e:
        messages.error(request, f"Classification failed: {e.message}")
        return redirect("ticket_detail", ref=ref)

    subcategory_detail = request.POST.get("subcategory_detail", "").strip()[:200]

    # Use urgency override if provided and valid, otherwise use computed
    if urgency_override and urgency_override in dict(Urgency.choices):
        final_urgency = urgency_override
        classification_method = "manual_override"
    else:
        final_urgency = result.urgency
        classification_method = "manual"

    changes = {
        "category": result.category,
        "subcategory": result.subcategory,
        "urgency": final_urgency,
        "subcategory_detail": subcategory_detail if result.subcategory == "other" else "",
    }

    # Auto-triage: if ticket is NEW, transition to TRIAGED
    if ticket.status == "new":
        changes["status"] = "triaged"
        changes["triaged_at"] = timezone.now()

    try:
        updated_ticket = tickets_repo.update_ticket(ticket.id, changes, expected_updated_at=expected_updated_at)
    except StaleUpdateError:
        messages.error(request, "This ticket was modified by another user. Please refresh and try again.")
        return redirect("ticket_detail", ref=ref)

    # Log auto-triage transition event
    if ticket.status == "new" and "status" in changes:
        triage_event = EventEntry(
            action="transitioned",
            old_value="new",
            new_value="triaged",
            metadata={"trigger_action": "triage"},
        )
        eventlog_repo.log_event(ticket_id=ticket.id, event=triage_event, actor_id=request.user.id)
        send_notification(
            event_type="status_changed",
            ticket=updated_ticket,
            old_status="new",
            new_status="triaged",
        )

    event = make_classify_event(
        old_category=ticket.category or "",
        old_urgency=ticket.urgency or "",
        result=result,
        classification_method=classification_method,
    )
    eventlog_repo.log_event(ticket_id=ticket.id, event=event, actor_id=request.user.id)

    logger.info("Ticket TK-%08d classified as %s/%s (urgency=%s) by %s",
                ref, result.category, result.subcategory, final_urgency, request.user.email)
    messages.success(request, "Ticket classified.")
    return redirect("ticket_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["POST"])
def ticket_change_pathway_view(request, ref):
    """Allow staff to change a ticket's pathway (e.g. issue → suggestion)."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    new_pathway = request.POST.get("pathway", "").strip()
    valid_pathways = {p.value for p in Pathway}
    if new_pathway not in valid_pathways:
        messages.error(request, "Invalid pathway selected.")
        return redirect("ticket_detail", ref=ref)

    if new_pathway == ticket.pathway:
        messages.info(request, "Pathway is already set to that value.")
        return redirect("ticket_detail", ref=ref)

    raw_ts = request.POST.get("ticket_updated_at", "")
    expected_updated_at = None
    if raw_ts:
        try:
            expected_updated_at = dt_datetime.fromisoformat(raw_ts)
        except ValueError:
            pass

    old_pathway = ticket.pathway
    try:
        tickets_repo.update_ticket(ticket.id, {"pathway": new_pathway}, expected_updated_at=expected_updated_at)
    except StaleUpdateError:
        messages.error(request, "This ticket was modified by another user. Please refresh and try again.")
        return redirect("ticket_detail", ref=ref)

    old_label = dict(Pathway.choices).get(old_pathway, old_pathway)
    new_label = dict(Pathway.choices).get(new_pathway, new_pathway)
    event = EventEntry(
        action="pathway_changed",
        old_value=old_label,
        new_value=new_label,
    )
    eventlog_repo.log_event(ticket_id=ticket.id, event=event, actor_id=request.user.id)

    logger.info("Ticket TK-%08d pathway changed from %s to %s by %s", ref, old_pathway, new_pathway, request.user.email)
    messages.success(request, f"Pathway changed to {new_label}.")
    next_url = request.POST.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return HttpResponseRedirect(next_url)
    return redirect("ticket_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="10/m", method="POST", block=True)
@require_http_methods(["POST"])
def ticket_ai_accept_view(request, ref):
    """Accept AI triage suggestions and apply them to the ticket."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    # Parse optimistic lock timestamp
    raw_ts = request.POST.get("ticket_updated_at", "")
    expected_updated_at = None
    if raw_ts:
        try:
            expected_updated_at = dt_datetime.fromisoformat(raw_ts)
        except ValueError:
            pass

    ai_triage = ticket.ai_triage if isinstance(ticket.ai_triage, dict) else None
    if not ai_triage or "classification" not in ai_triage:
        messages.error(request, "No AI triage data available to accept.")
        return redirect("ticket_detail", ref=ref)

    cls = ai_triage["classification"]
    cat = cls.get("category", "")
    sub = cls.get("subcategory", "")
    urg = cls.get("urgency", "")

    # Validate category/subcategory still exist in CATEGORY_TREE
    if cat not in CATEGORY_TREE:
        messages.error(request, "AI suggested category no longer exists.")
        return redirect("ticket_detail", ref=ref)
    if sub not in CATEGORY_TREE[cat].get("subcategories", {}):
        messages.error(request, "AI suggested subcategory no longer exists.")
        return redirect("ticket_detail", ref=ref)
    valid_urgencies = {u.value for u in Urgency}
    if urg not in valid_urgencies:
        messages.error(request, "AI suggested urgency is invalid.")
        return redirect("ticket_detail", ref=ref)

    # Clamp AI urgency to subcategory bounds
    bounds = get_urgency_bounds(cat, sub)
    if bounds is not None:
        floor_urg, ceiling_urg = bounds
        ai_rank = urgency_rank(Urgency(urg))
        clamped_rank = max(urgency_rank(floor_urg), min(ai_rank, urgency_rank(ceiling_urg)))
        urg = URGENCY_ORDER[clamped_rank].value

    # Apply classification via classify service
    try:
        result = classify_ticket(ClassifyInput(
            category=cat, subcategory=sub,
        ))
    except InvalidCategoryError as e:
        messages.error(request, f"Classification failed: {e.message}")
        return redirect("ticket_detail", ref=ref)

    # Build changes dict: classification + optional auto-triage
    changes = {
        "category": result.category,
        "subcategory": result.subcategory,
        "urgency": urg,
    }

    # Auto-triage: if NEW, also transition to TRIAGED
    auto_triaged = False
    if ticket.status == "new":
        try:
            triage_result = validate_and_transition(
                TransitionInput(current_status=ticket.status, action="triage"),
                category=result.category,
            )
            changes["status"] = triage_result.new_status
            changes["triaged_at"] = timezone.now()
            auto_triaged = True
        except InvalidTransitionError:
            pass

    # Single update call with all changes
    try:
        updated_ticket = tickets_repo.update_ticket(ticket.id, changes, expected_updated_at=expected_updated_at)
    except StaleUpdateError:
        messages.error(request, "This ticket was modified by another user. Please refresh and try again.")
        return redirect("ticket_detail", ref=ref)

    # Log classification event
    event = make_classify_event(
        old_category=ticket.category or "",
        old_urgency=ticket.urgency or "",
        result=result,
        classification_method="ai_accepted",
    )
    eventlog_repo.log_event(ticket_id=ticket.id, event=event, actor_id=request.user.id)

    # Log transition event if auto-triaged
    if auto_triaged:
        triage_event = make_transition_event(triage_result)
        eventlog_repo.log_event(ticket_id=ticket.id, event=triage_event, actor_id=request.user.id)
        send_notification(
            event_type="status_changed",
            ticket=updated_ticket,
            old_status="new",
            new_status="triaged",
        )

    logger.info("Ticket TK-%08d AI classification accepted by %s", ref, request.user.email)
    if auto_triaged:
        messages.success(request, "AI suggestions applied and ticket triaged.")
    else:
        messages.success(request, "AI suggestions applied.")
    return redirect("ticket_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="5/m", method="POST", block=True)
@require_http_methods(["POST"])
def ticket_reanalyze_view(request, ref):
    """Re-run AI triage analysis on a ticket."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    # Admin-only for re-analysis after triage
    if ticket.category and request.user.role != Role.ADMIN:
        messages.error(request, "Only admins can re-analyze tickets after triage.")
        return redirect("ticket_detail", ref=ref)

    # Parse optimistic lock timestamp
    raw_ts = request.POST.get("ticket_updated_at", "")
    expected_updated_at = None
    if raw_ts:
        try:
            expected_updated_at = dt_datetime.fromisoformat(raw_ts)
        except ValueError:
            pass

    org_context = ""
    if ticket.organization_id:
        try:
            _org = organizations_repo.get_organization(ticket.organization_id)
            org_context = _org.client_profile or ""
        except NotFoundError:
            pass
    try:
        triage_adapter = get_triage_adapter()
        triage_input = AiTriageInput(
            ticket_id=ticket.id,
            title=ticket.title,
            description=ticket.description,
            pathway=ticket.pathway,
            impact_scope=ticket.impact_scope or "unknown",
            organization_context=org_context,
        )
        triage_result = triage_adapter.analyze(triage_input)
        if triage_result is not None:
            tickets_repo.update_ticket(
                ticket.id,
                {"ai_triage": triage_result.model_dump(mode="json")},
                expected_updated_at=expected_updated_at,
            )
            cls = triage_result.classification
            event = EventEntry(
                action="ai_reanalysis",
                new_value=f"{cls.category}|{cls.subcategory}|{cls.urgency}",
            )
            eventlog_repo.log_event(ticket_id=ticket.id, event=event, actor_id=request.user.id)
            messages.success(request, "AI re-analysis complete.")
        else:
            messages.warning(request, "AI analysis returned no results.")
    except StaleUpdateError:
        messages.error(request, "This ticket was modified by another user. Please refresh and try again.")
    except Exception:
        if settings.DEBUG:
            raise
        logger.exception(
            "AI re-analysis failed for ticket TK-%08d",
            ref,
        )
        messages.error(request, "AI re-analysis failed. Please try again later.")

    return redirect("ticket_detail", ref=ref)


# ─────────────────────────────────────────────────────────────────────
# Comment views
# ─────────────────────────────────────────────────────────────────────


def _redirect_to_activity(ref):
    """Redirect to ticket detail scrolled to the Activity section."""
    return HttpResponseRedirect(
        reverse("ticket_detail", kwargs={"ref": ref}) + "#activity-card"
    )


@login_required
@ratelimit(key="user", rate="30/h", method="POST", block=True)
@require_http_methods(["POST"])
def comment_post_view(request, ref):
    """Post a comment on a ticket (public, internal, or on_behalf)."""
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    # Access check: same as ticket_detail_view
    is_staff = request.user.role in STAFF_ROLES
    is_owner = ticket.requester_id == request.user.id
    is_org_admin_for_ticket = (
        request.user.is_org_admin
        and request.user.organization_id is not None
        and ticket.organization_id == request.user.organization_id
    )

    if not is_staff and not is_owner and not is_org_admin_for_ticket:
        is_participant_access = participants_repo.is_participant(
            ticket_id=ticket.id,
            user_email=request.user.email,
        )
        if not is_participant_access:
            raise Http404

    # Validate comment_type
    _ALLOWED_COMMENT_TYPES = {"public", "internal", "on_behalf", "stacktrace"}
    comment_type = request.POST.get("comment_type", "public").strip()
    if comment_type not in _ALLOWED_COMMENT_TYPES:
        return HttpResponseBadRequest("Invalid comment type.")

    # Staff-only gate for internal and on_behalf
    if comment_type in ("internal", "on_behalf") and not is_staff:
        return HttpResponseForbidden()

    # Stacktrace gate: only allowed emails can post
    if comment_type == "stacktrace":
        if request.user.email not in settings.STACKTRACE_ALLOWED_EMAILS:
            return HttpResponseForbidden()

    # Validate body
    body = request.POST.get("body", "").strip()
    if not body:
        messages.error(request, "Comment body cannot be empty.")
        return _redirect_to_activity(ref)

    if len(body) > 50_000:
        messages.error(request, "Comment body cannot exceed 50,000 characters.")
        return _redirect_to_activity(ref)

    # Parse optional parent_id
    raw_parent_id = request.POST.get("parent_id", "").strip()
    parent_id = None
    if raw_parent_id:
        try:
            parent_id = UUID(raw_parent_id)
        except ValueError:
            parent_id = None

    # Render markdown
    body_rendered = render_markdown(body)

    # operator-internal ticket side selection
    timeline_side = None
    is_operator_internal = ticket.organization_slug in settings.STAFF_ORG_SLUGS
    if is_operator_internal and is_staff:
        raw_side = request.POST.get("timeline_side", "").strip()
        if raw_side in ("left", "right"):
            timeline_side = raw_side

    # Create comment via repo (flat enforcement happens in repo)
    comment = comments_repo.create_comment(
        ticket_id=ticket.id,
        author_id=request.user.id,
        body=body,
        body_rendered=body_rendered,
        comment_type=comment_type,
        parent_id=parent_id,
        timeline_side=timeline_side,
    )

    # Parse mentions and create CommentMention rows
    mention_ids = extract_mention_ids(body)
    if mention_ids:
        comments_repo.create_mentions(comment.id, mention_ids)

    # BCC->CC promotion: if author is a BCC participant posting non-internal
    if comment_type != "internal":
        participants_repo.promote_bcc_to_cc(ticket.id, request.user.email)

    # Auto-CC/BCC for @mentioned users
    for uid in mention_ids:
        if uid == request.user.id:
            continue  # skip self-mentions
        if uid == ticket.requester_id:
            continue  # requester is already involved
        # Look up the user to get their email
        try:
            mentioned_user = users_repo.get_user(uid)
        except NotFoundError:
            continue
        try:
            with transaction.atomic():
                participants_repo.add_participant(
                    ticket_id=ticket.id,
                    email=mentioned_user.email,
                    user_id=mentioned_user.id,
                    added_by_id=request.user.id,
                    is_bcc=(comment_type == "internal"),
                )
        except ConflictError:
            pass  # already a participant — skip silently

    # Send comment notification (fire-and-forget)
    if comment_type == "stacktrace":
        # Stacktrace: only notify @mentioned users who are in the allowlist
        stacktrace_mention_ids = [
            uid for uid in mention_ids
            if uid != request.user.id  # skip self
        ]
        if stacktrace_mention_ids:
            send_comment_notification(
                ticket=ticket,
                comment_type=comment_type,
                author_id=request.user.id,
                author_name=request.user.full_name,
                body_preview="(private stacktrace comment)",
                mention_ids=stacktrace_mention_ids,
            )
    else:
        send_comment_notification(
            ticket=ticket,
            comment_type=comment_type,
            author_id=request.user.id,
            author_name=request.user.full_name,
            body_preview=body[:200],
            mention_ids=mention_ids,
        )

    # Handle comment file attachments
    uploaded_files = request.FILES.getlist("comment_attachments")
    if uploaded_files:
        max_per_comment = settings.MAX_ATTACHMENTS_PER_TICKET
        if len(uploaded_files) > max_per_comment:
            messages.warning(
                request,
                "Maximum %d files per comment. Only the first %d were attached."
                % (max_per_comment, max_per_comment),
            )
            uploaded_files = uploaded_files[:max_per_comment]

        storage = get_storage_adapter()
        for f in uploaded_files:
            # Validate size
            if f.size > settings.ATTACHMENTS_MAX_BYTES:
                messages.warning(request, "'%s' exceeds the 25 MB size limit." % f.name)
                continue
            # Validate content type
            if f.content_type not in settings.ATTACHMENTS_ALLOWED_CONTENT_TYPES:
                messages.warning(request, "'%s' has an unsupported file type (%s)." % (f.name, f.content_type))
                continue
            # Validate magic bytes
            magic_err = check_magic_bytes(f, f.content_type)
            if magic_err:
                messages.warning(request, magic_err)
                continue
            try:
                key_hint = "comments/%s/%s/%s" % (ticket.id, comment.id, f.name)
                key = storage.upload(
                    f.read(),
                    key_hint=key_hint,
                    content_type=f.content_type,
                )
                comments_repo.create_comment_attachment(
                    comment_id=comment.id,
                    file_key=key,
                    filename=f.name,
                    content_type=f.content_type,
                    size_bytes=f.size,
                )
            except StorageError:
                logger.warning(
                    "Failed to upload '%s' for comment %s on ticket TK-%08d",
                    f.name, comment.id, ref,
                    exc_info=True,
                )
                messages.warning(
                    request,
                    "File '%s' could not be uploaded. Your comment was still posted." % f.name,
                )

    # Log event — skip for stacktrace (invisible to all other users)
    if comment_type != "stacktrace":
        event = EventEntry(
            action="comment_added",
            new_value=comment_type,
        )
        eventlog_repo.log_event(
            ticket_id=ticket.id,
            event=event,
            actor_id=request.user.id,
        )

    # Log side selection as system event for operator-internal tickets
    if timeline_side is not None:
        side_label = "Technical Team" if timeline_side == "left" else "Stakeholder / Requester"
        eventlog_repo.log_event(
            ticket_id=ticket.id,
            event=EventEntry(
                action="side_selected",
                new_value=side_label,
            ),
            actor_id=request.user.id,
        )

    if comment_type != "stacktrace":
        logger.info(
            "Comment posted on ticket TK-%08d by %s (type=%s)",
            ref, request.user.email, comment_type,
        )

    # Handle split-button status transition (staff only)
    _SPLIT_ACTIONS = {"start", "resolve"}
    status_transition = request.POST.get("status_transition", "").strip()
    if status_transition and status_transition in _SPLIT_ACTIONS and is_staff:
        try:
            result = validate_and_transition(
                TransitionInput(current_status=ticket.status, action=status_transition),
                category=ticket.category,
                assignee_id=ticket.assignee_id,
            )
        except InvalidTransitionError as e:
            messages.warning(request, "Comment posted, but status transition failed: %s" % e.message)
            return _redirect_to_activity(ref)

        now = timezone.now()
        changes = {"status": result.new_status}
        if status_transition == "start":
            changes["started_at"] = now
        elif status_transition == "resolve":
            changes["resolved_at"] = now

        try:
            updated_ticket = tickets_repo.update_ticket(ticket.id, changes)
        except StaleUpdateError:
            messages.warning(
                request,
                "Comment posted, but status transition failed: ticket was modified by another user.",
            )
            return _redirect_to_activity(ref)

        transition_event = make_transition_event(result)
        eventlog_repo.log_event(
            ticket_id=ticket.id,
            event=transition_event,
            actor_id=request.user.id,
        )

        _event_map = {"resolved": "ticket_resolved"}
        _notif_event = _event_map.get(result.new_status, "status_changed")
        send_notification(
            event_type=_notif_event,
            ticket=updated_ticket,
            old_status=result.old_status,
            new_status=result.new_status,
        )

        logger.info(
            "Split-button transition TK-%08d %s -> %s by %s",
            ref, result.old_status, result.new_status, request.user.email,
        )
        messages.success(
            request,
            "Comment added and ticket transitioned to %s." % TicketStatus(result.new_status).label,
        )
        return _redirect_to_activity(ref)

    messages.success(request, "Comment added.")
    return _redirect_to_activity(ref)


@login_required
@require_GET
def comment_thread_view(request, ref, comment_id):
    """Thread view — shows a single thread (root + replies)."""
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    is_staff = request.user.role in STAFF_ROLES
    is_owner = ticket.requester_id == request.user.id
    is_org_admin_for_ticket = (
        request.user.is_org_admin
        and request.user.organization_id is not None
        and ticket.organization_id == request.user.organization_id
    )

    if not is_staff and not is_owner and not is_org_admin_for_ticket:
        is_participant_access = participants_repo.is_participant(
            ticket_id=ticket.id,
            user_email=request.user.email,
        )
        if not is_participant_access:
            raise Http404

    # Verify comment belongs to this ticket
    try:
        root_comment = comments_repo.get_comment(comment_id)
    except NotFoundError:
        raise Http404
    if root_comment.ticket_id != ticket.id:
        raise Http404

    # If root is internal and user is not staff, deny access
    if root_comment.comment_type == "internal" and not is_staff:
        raise Http404

    # Stacktrace threads: only allowed users
    is_stacktrace_user = request.user.email in settings.STACKTRACE_ALLOWED_EMAILS
    if root_comment.comment_type == "stacktrace" and not is_stacktrace_user:
        raise Http404

    # Get thread comments
    thread_comments = comments_repo.list_thread(
        comment_id, include_internal=is_staff, include_stacktrace=is_stacktrace_user,
    )

    # Build timeline items (thread-only, no events)
    timeline_items = [
        {"type": "comment", "item": c, "created_at": c.created_at}
        for c in thread_comments
    ]

    # Attachments and participants still needed for the detail template
    attachments = attachments_repo.list_attachments(ticket.id)
    participants = participants_repo.list_participants(ticket.id)

    # SLA summary for staff
    sla_summary = None
    if is_staff:
        now = timezone.now()
        sla_summary = compute_sla_summary(
            urgency=ticket.urgency,
            created_at=ticket.created_at,
            triaged_at=ticket.triaged_at,
            resolved_at=ticket.resolved_at,
            status=ticket.status,
            now=now,
        )

    # Build action context for staff
    ai_triage = None
    if is_staff:
        valid_transitions = get_valid_transitions(TicketStatus(ticket.status))
        staff_users = users_repo.list_staff_users()
        category_tree_json = json.dumps({
            cat_key: {
                "label": cat_data["label"],
                "subcategories": [
                    {"key": sub_key, "label": sub_data["label"]}
                    for sub_key, sub_data in cat_data.get("subcategories", {}).items()
                ],
            }
            for cat_key, cat_data in CATEGORY_TREE.items()
        })
        ai_triage = ticket.ai_triage if isinstance(ticket.ai_triage, dict) else None
        if ai_triage and "classification" in ai_triage:
            cat_key = ai_triage["classification"].get("category", "")
            sub_key = ai_triage["classification"].get("subcategory", "")
            cat_data = CATEGORY_TREE.get(cat_key, {})
            ai_triage["category_label"] = cat_data.get("label", cat_key)
            sub_data = cat_data.get("subcategories", {}).get(sub_key, {})
            ai_triage["subcategory_label"] = sub_data.get("label", sub_key)
    else:
        valid_transitions = {}
        staff_users = []
        category_tree_json = "{}"

    # Annotate comments with edit/delete permissions
    _annotate_comment_permissions(timeline_items, request.user, ticket)

    # Description edit permission and version history
    user_can_edit_description = can_edit_description(
        editor_role=request.user.role,
        editor_id=request.user.id,
        requester_id=ticket.requester_id,
    )
    description_has_versions = descriptions_repo.has_versions(ticket.id)

    is_operator_internal = ticket.organization_slug in settings.STAFF_ORG_SLUGS

    # Compute default timeline side for operator-internal tickets
    default_timeline_side = "left"
    if is_operator_internal:
        if request.user.id == ticket.requester_id:
            default_timeline_side = "right"
        elif ticket.assignee_id and request.user.id == ticket.assignee_id:
            default_timeline_side = "left"
        else:
            last_side = comments_repo.get_last_timeline_side(ticket.id, request.user.id)
            if last_side:
                default_timeline_side = last_side

    return render(request, "tickets/ticket_detail.html", {
        "ticket": ticket,
        "events": [],
        "attachments": attachments,
        "participants": participants,
        "timeline_items": timeline_items,
        "is_staff": is_staff,
        "is_org_admin_for_ticket": is_org_admin_for_ticket,
        "is_operator_internal": is_operator_internal,
        "default_timeline_side": default_timeline_side,
        "is_thread_view": True,
        "thread_root_id": str(comment_id),
        "thread_root_ids": set(),
        "thread_color_map": {},
        "valid_transitions": valid_transitions,
        "staff_users": staff_users,
        "category_tree": CATEGORY_TREE,
        "category_tree_json": category_tree_json,
        "category_choices": [("", "Select category")] + [(k, v.get("label", k)) for k, v in CATEGORY_TREE.items()],
        "ai_triage": ai_triage,
        # Phase 7 — multi-assign picker context (mirrors ticket_detail_view)
        "available_assignees": [u for u in staff_users if u.id not in {a.user_id for a in ticket.assignees}],
        "max_assignees": MAX_ASSIGNEES_PER_TICKET,
        "sla_summary": sla_summary,
        "ticket_updated_at": ticket.updated_at.isoformat() if ticket.updated_at else "",
        "can_edit_description": user_can_edit_description,
        "description_has_versions": description_has_versions,
        "is_stacktrace_user": is_stacktrace_user,
    })


# ─────────────────────────────────────────────────────────────────────
# Comment edit / delete / version views
# ─────────────────────────────────────────────────────────────────────


def _check_ticket_access(request, ref):
    """Shared access check returning (ticket, is_staff, is_org_admin_for_ticket)."""
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    is_staff = request.user.role in STAFF_ROLES
    is_owner = ticket.requester_id == request.user.id
    is_org_admin_for_ticket = (
        request.user.is_org_admin
        and request.user.organization_id is not None
        and ticket.organization_id == request.user.organization_id
    )

    if not is_staff and not is_owner and not is_org_admin_for_ticket:
        is_participant_access = participants_repo.is_participant(
            ticket_id=ticket.id,
            user_email=request.user.email,
        )
        if not is_participant_access:
            raise Http404

    return ticket, is_staff, is_org_admin_for_ticket


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["POST"])
def comment_edit_view(request, ref, comment_id):
    """Edit a comment's body (and optionally re-thread)."""
    ticket, is_staff, is_org_admin_for_ticket = _check_ticket_access(request, ref)

    try:
        comment = comments_repo.get_comment(comment_id)
    except NotFoundError:
        raise Http404
    if comment.ticket_id != ticket.id:
        raise Http404

    # Stacktrace comments: only allowed users can edit
    if comment.comment_type == "stacktrace" and request.user.email not in settings.STACKTRACE_ALLOWED_EMAILS:
        raise Http404

    # Permission check via pure service
    if not can_edit_comment(
        editor_role=request.user.role,
        editor_id=request.user.id,
        editor_org_id=request.user.organization_id,
        is_editor_org_admin=request.user.is_org_admin,
        comment_author_id=comment.author_id,
        comment_author_org_id=comment.author_org_id,
        comment_type=comment.comment_type,
        is_deleted=comment.is_deleted,
    ):
        return HttpResponseForbidden()

    # Validate body
    new_body = request.POST.get("body", "").strip()
    if not new_body:
        messages.error(request, "Comment body cannot be empty.")
        return _redirect_to_activity(ref)
    if len(new_body) > 50_000:
        messages.error(request, "Comment body cannot exceed 50,000 characters.")
        return _redirect_to_activity(ref)

    # Re-render markdown
    new_body_rendered = render_markdown(new_body)

    # Parse optional parent_id for retroactive threading
    raw_parent_id = request.POST.get("parent_id", "").strip()
    parent_kwargs = {}
    if raw_parent_id == "__clear__":
        parent_kwargs["new_parent_id"] = None
    elif raw_parent_id:
        try:
            parent_kwargs["new_parent_id"] = UUID(raw_parent_id)
        except ValueError:
            pass  # leave parent_id unchanged

    # Parse optimistic lock timestamp
    raw_ts = request.POST.get("expected_updated_at", "").strip()
    expected_updated_at = None
    if raw_ts:
        try:
            expected_updated_at = dt_datetime.fromisoformat(raw_ts)
        except ValueError:
            pass

    try:
        comments_repo.edit_comment(
            comment_id,
            new_body,
            new_body_rendered,
            request.user.id,
            expected_updated_at=expected_updated_at,
            **parent_kwargs,
        )
    except StaleUpdateError:
        messages.error(request, "This comment was modified by another user. Please refresh and try again.")
        return _redirect_to_activity(ref)

    # Log event — skip for stacktrace
    if comment.comment_type != "stacktrace":
        event = EventEntry(
            action="comment_edited",
            new_value=str(comment_id),
        )
        eventlog_repo.log_event(
            ticket_id=ticket.id,
            event=event,
            actor_id=request.user.id,
        )

        logger.info("Comment %s edited on ticket TK-%08d by %s", comment_id, ref, request.user.email)
    messages.success(request, "Comment updated.")
    return _redirect_to_activity(ref)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["POST"])
def comment_delete_view(request, ref, comment_id):
    """Delete a comment — soft or hard depending on user role."""
    ticket, is_staff, is_org_admin_for_ticket = _check_ticket_access(request, ref)

    try:
        comment = comments_repo.get_comment(comment_id)
    except NotFoundError:
        raise Http404
    if comment.ticket_id != ticket.id:
        raise Http404

    # Stacktrace comments: only allowed users can delete
    if comment.comment_type == "stacktrace" and request.user.email not in settings.STACKTRACE_ALLOWED_EMAILS:
        raise Http404

    # Permission check via pure service
    allowed, delete_type = can_delete_comment(
        editor_role=request.user.role,
        editor_id=request.user.id,
        editor_org_id=request.user.organization_id,
        is_editor_org_admin=request.user.is_org_admin,
        comment_author_id=comment.author_id,
        comment_author_org_id=comment.author_org_id,
        comment_type=comment.comment_type,
        is_deleted=comment.is_deleted,
    )
    if not allowed:
        return HttpResponseForbidden()

    # Compute logical deleter role
    deleter_role = _get_logical_role(request.user)

    if delete_type == "hard":
        comments_repo.hard_delete_comment(comment_id)
        action = "comment_hard_deleted"
    else:
        comments_repo.soft_delete_comment(
            comment_id,
            deleter_id=request.user.id,
            deleter_role=deleter_role,
        )
        action = "comment_deleted"

    # Log event — skip for stacktrace (invisible to all other users)
    if comment.comment_type != "stacktrace":
        event = EventEntry(
            action=action,
            new_value=str(comment_id),
        )
        eventlog_repo.log_event(
            ticket_id=ticket.id,
            event=event,
            actor_id=request.user.id,
        )

        logger.info(
            "Comment %s %s on ticket TK-%08d by %s",
            comment_id, delete_type + "-deleted", ref, request.user.email,
        )
    messages.success(request, "Comment deleted.")
    return _redirect_to_activity(ref)


@login_required
@require_GET
def comment_versions_view(request, ref, comment_id):
    """Return JSON of version history for a comment (for Alpine.js version browser)."""
    ticket, is_staff, is_org_admin_for_ticket = _check_ticket_access(request, ref)

    try:
        comment = comments_repo.get_comment(comment_id)
    except NotFoundError:
        raise Http404
    if comment.ticket_id != ticket.id:
        raise Http404

    versions = comments_repo.list_comment_versions(comment_id)

    # Include current version as the latest
    data = [
        {
            "version_number": v.version_number,
            "body": v.body,
            "edited_by_name": v.edited_by_name,
            "edited_at": v.edited_at.isoformat(),
        }
        for v in versions
    ]
    # Add current body as the latest "version"
    data.append({
        "version_number": len(versions) + 1,
        "body": comment.body,
        "edited_by_name": "Current",
        "edited_at": comment.updated_at.isoformat(),
    })

    return JsonResponse(data, safe=False)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["POST"])
def description_edit_view(request, ref):
    """Edit a ticket's description with version history."""
    ticket, is_staff, is_org_admin_for_ticket = _check_ticket_access(request, ref)

    # Permission check via pure service
    if not can_edit_description(
        editor_role=request.user.role,
        editor_id=request.user.id,
        requester_id=ticket.requester_id,
    ):
        return HttpResponseForbidden()

    # Validate description
    new_description = request.POST.get("description", "").strip()
    if not new_description:
        messages.error(request, "Description cannot be empty.")
        return redirect("ticket_detail", ref=ref)

    # Parse optimistic lock timestamp
    raw_ts = request.POST.get("ticket_updated_at", "").strip()
    expected_updated_at = None
    if raw_ts:
        try:
            expected_updated_at = dt_datetime.fromisoformat(raw_ts)
        except ValueError:
            pass

    try:
        descriptions_repo.edit_description(
            ticket.id,
            new_description,
            request.user.id,
            expected_updated_at=expected_updated_at,
        )
    except StaleUpdateError:
        messages.error(request, "This ticket was modified by another user. Please refresh and try again.")
        return redirect("ticket_detail", ref=ref)

    # Log event
    event = EventEntry(
        action="description_edited",
        new_value="",
    )
    eventlog_repo.log_event(
        ticket_id=ticket.id,
        event=event,
        actor_id=request.user.id,
    )

    logger.info("Description edited on ticket TK-%08d by %s", ref, request.user.email)
    messages.success(request, "Description updated.")
    return redirect("ticket_detail", ref=ref)


@login_required
@require_GET
def description_versions_view(request, ref):
    """Return JSON of version history for a ticket's description."""
    ticket, is_staff, is_org_admin_for_ticket = _check_ticket_access(request, ref)

    versions = descriptions_repo.list_description_versions(ticket.id)

    data = [
        {
            "version_number": v.version_number,
            "body": v.body,
            "edited_by_name": v.edited_by_name,
            "edited_at": v.edited_at.isoformat(),
        }
        for v in versions
    ]
    # Add current description as the latest "version"
    data.append({
        "version_number": len(versions) + 1,
        "body": ticket.description,
        "edited_by_name": "Current",
        "edited_at": ticket.updated_at.isoformat(),
    })

    return JsonResponse(data, safe=False)


# ─────────────────────────────────────────────────────────────────────
# @Mention search + Participant management views
# ─────────────────────────────────────────────────────────────────────


@login_required
@ratelimit(key="user", rate="60/m", method="GET", block=True)
@require_GET
def mention_search_view(request, ref):
    """
    Return JSON array of mentionable users for the @mention autocomplete.

    Same access check as ticket_detail_view. Prioritizes participants > org > staff.
    Max 10 results. Excludes self.
    """
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    # Access check
    is_staff = request.user.role in STAFF_ROLES
    is_owner = ticket.requester_id == request.user.id
    is_org_admin_for_ticket = (
        request.user.is_org_admin
        and request.user.organization_id is not None
        and ticket.organization_id == request.user.organization_id
    )
    if not is_staff and not is_owner and not is_org_admin_for_ticket:
        is_participant_access = participants_repo.is_participant(
            ticket_id=ticket.id,
            user_email=request.user.email,
        )
        if not is_participant_access:
            raise Http404

    query = request.GET.get("q", "").strip()
    if len(query) < 1:
        return JsonResponse([], safe=False)

    results = users_repo.search_mentionable_users(
        query=query,
        ticket_id=ticket.id,
        requester_org_id=ticket.organization_id,
        limit=10,
    )

    # Exclude self
    data = [
        {
            "id": str(u.id),
            "name": u.full_name,
            "email": u.email,
            "role": u.role,
        }
        for u in results
        if u.id != request.user.id
    ]

    return JsonResponse(data, safe=False)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["POST"])
def participant_add_view(request, ref):
    """Add a CC participant to a ticket by email. Anyone involved can add."""
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    # Access check: same as ticket_detail_view
    is_staff = request.user.role in STAFF_ROLES
    is_owner = ticket.requester_id == request.user.id
    is_org_admin_for_ticket = (
        request.user.is_org_admin
        and request.user.organization_id is not None
        and ticket.organization_id == request.user.organization_id
    )
    if not is_staff and not is_owner and not is_org_admin_for_ticket:
        is_participant_access = participants_repo.is_participant(
            ticket_id=ticket.id,
            user_email=request.user.email,
        )
        if not is_participant_access:
            raise Http404

    email = request.POST.get("email", "").strip().lower()
    if not email:
        messages.error(request, "Email is required.")
        return redirect("ticket_detail", ref=ref)

    try:
        django_validate_email(email)
    except DjangoValidationError:
        messages.error(request, "Invalid email address.")
        return redirect("ticket_detail", ref=ref)

    # Look up user by email to link user_id
    user_detail = users_repo.get_user_by_email(email)
    user_id = user_detail.id if user_detail else None

    try:
        with transaction.atomic():
            participants_repo.add_participant(
                ticket_id=ticket.id,
                email=email,
                user_id=user_id,
                added_by_id=request.user.id,
            )
    except ConflictError:
        messages.warning(request, f"{email} is already a participant.")
        return redirect("ticket_detail", ref=ref)

    # Log event
    event = EventEntry(
        action="participant_added",
        new_value=email,
    )
    eventlog_repo.log_event(
        ticket_id=ticket.id,
        event=event,
        actor_id=request.user.id,
    )

    logger.info("Participant %s added to TK-%08d by %s", email, ref, request.user.email)
    messages.success(request, f"{email} added as a participant.")
    return redirect("ticket_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_http_methods(["POST"])
def participant_remove_view(request, ref):
    """
    Remove a participant from a ticket.

    Staff can remove anyone. Org admins can remove same-org members.
    Clients can only remove themselves (leave ticket).
    """
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    # Access check
    is_staff = request.user.role in STAFF_ROLES
    is_owner = ticket.requester_id == request.user.id
    is_org_admin_for_ticket = (
        request.user.is_org_admin
        and request.user.organization_id is not None
        and ticket.organization_id == request.user.organization_id
    )
    if not is_staff and not is_owner and not is_org_admin_for_ticket:
        is_participant_access = participants_repo.is_participant(
            ticket_id=ticket.id,
            user_email=request.user.email,
        )
        if not is_participant_access:
            raise Http404

    raw_participant_id = request.POST.get("participant_id", "").strip()
    if not raw_participant_id:
        return HttpResponseBadRequest("participant_id is required.")

    try:
        participant_id = UUID(raw_participant_id)
    except ValueError:
        return HttpResponseBadRequest("Invalid participant ID.")

    # Fetch participants to verify permissions
    participants = participants_repo.list_participants(ticket.id)
    target_participant = None
    for p in participants:
        if p.id == participant_id:
            target_participant = p
            break

    if target_participant is None:
        messages.error(request, "Participant not found.")
        return redirect("ticket_detail", ref=ref)

    # Permission check: portal admin can remove anyone, user can remove self only
    is_portal_admin = request.user.role == "admin"
    is_self_remove = target_participant.user_id == request.user.id

    if not is_portal_admin and not is_self_remove:
        messages.error(request, "Only portal admins can remove other participants.")
        return HttpResponseForbidden()

    try:
        participants_repo.remove_participant(participant_id, ticket.id)
    except NotFoundError:
        messages.error(request, "Participant not found.")
        return redirect("ticket_detail", ref=ref)

    # Log event
    event = EventEntry(
        action="participant_removed",
        new_value=target_participant.email,
    )
    eventlog_repo.log_event(
        ticket_id=ticket.id,
        event=event,
        actor_id=request.user.id,
    )

    logger.info(
        "Participant %s removed from TK-%08d by %s",
        target_participant.email, ref, request.user.email,
    )
    messages.success(request, f"{target_participant.email} removed from participants.")
    return redirect("ticket_detail", ref=ref)


# ─────────────────────────────────────────────────────────────────────
# ── Comment attachment download ─────────────────────────────────────


@require_GET
@login_required
def comment_attachment_download_view(request, ref, comment_id, attachment_id):
    """Download a comment attachment via signed URL redirect."""
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    # Access check
    is_staff = request.user.role in STAFF_ROLES
    is_owner = ticket.requester_id == request.user.id
    is_org_admin_for_ticket = (
        request.user.is_org_admin
        and request.user.organization_id is not None
        and ticket.organization_id == request.user.organization_id
    )

    if not is_staff and not is_owner and not is_org_admin_for_ticket:
        is_participant_access = participants_repo.is_participant(
            ticket_id=ticket.id,
            user_email=request.user.email,
        )
        if not is_participant_access:
            raise Http404

    # Fetch the attachment
    try:
        att = comments_repo.get_comment_attachment(attachment_id)
    except NotFoundError:
        raise Http404

    # Verify attachment belongs to the right comment and ticket
    if att.comment_id != comment_id:
        raise Http404

    # Load comment to verify ticket and visibility
    try:
        comment = comments_repo.get_comment(comment_id)
    except NotFoundError:
        raise Http404

    if comment.ticket_id != ticket.id:
        raise Http404

    # Internal note attachments: staff-only
    if comment.comment_type == "internal" and not is_staff:
        return HttpResponseForbidden()

    # Stacktrace attachments: only allowed users
    if comment.comment_type == "stacktrace" and request.user.email not in settings.STACKTRACE_ALLOWED_EMAILS:
        raise Http404

    # Generate signed URL and redirect
    storage = get_storage_adapter()
    try:
        signed_url = storage.get_signed_url(att.file_key)
    except StorageError:
        logger.warning(
            "Failed to generate signed URL for comment attachment %s",
            attachment_id,
            exc_info=True,
        )
        raise Http404

    # Local storage returns file:// URLs — serve inline instead of redirect
    if signed_url.startswith("file://"):
        from pathlib import Path as _Path
        local_path = _Path(signed_url.replace("file://", ""))
        if local_path.is_file():
            response = HttpResponse(
                local_path.read_bytes(),
                content_type=att.content_type,
            )
            response["Content-Disposition"] = 'inline; filename="%s"' % att.filename
            return response
        raise Http404

    return HttpResponseRedirect(signed_url)


@login_required
@require_POST
def markdown_preview_view(request, ref):
    """Render Markdown body to HTML (HTMX live preview endpoint)."""
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    # Access check: same as ticket_detail_view
    is_staff = request.user.role in STAFF_ROLES
    is_owner = ticket.requester_id == request.user.id
    is_org_admin_for_ticket = (
        request.user.is_org_admin
        and request.user.organization_id is not None
        and ticket.organization_id == request.user.organization_id
    )

    if not is_staff and not is_owner and not is_org_admin_for_ticket:
        is_participant_access = participants_repo.is_participant(
            ticket_id=ticket.id,
            user_email=request.user.email,
        )
        if not is_participant_access:
            raise Http404

    body = request.POST.get("body", "").strip()
    if not body:
        return HttpResponse(
            '<p class="text-sm text-gray-500 italic">Nothing to preview.</p>',
            content_type="text/html",
        )

    html = render_markdown(body)
    return HttpResponse(
        '<div class="prose prose-sm prose-invert max-w-none">%s</div>' % html,
        content_type="text/html",
    )


# ── Hide resolved / cancelled preference ──────────────────────────


@login_required
@require_POST
def toggle_hide_status_view(request):
    """HTMX/AJAX endpoint — toggle hide_resolved or hide_cancelled for the current user."""
    field = request.POST.get("field", "")
    if field not in ("hide_resolved", "hide_cancelled"):
        return HttpResponseBadRequest("Invalid field")

    user = request.user
    current = getattr(user, field)
    setattr(user, field, not current)
    user.save(update_fields=[field, "updated_at"])

    return JsonResponse({"field": field, "value": not current})


# ── Unsubscribe views (public — no login required) ─────────────────


@ratelimit(key="ip", rate="20/m", method=["GET", "POST"], block=True)
def unsubscribe_ticket_view(request, token):
    """Per-ticket unsubscribe via notification_token UUID. No login required.

    GET  → show confirmation page with a button.
    POST → actually deactivate the participant.
    """
    # Validate token exists before showing anything
    from tickets.models import TicketParticipant
    participant = TicketParticipant.objects.filter(notification_token=token).first()
    if not participant:
        raise Http404

    if request.method == "POST":
        try:
            result = participants_repo.deactivate_participant_by_token(token)
        except NotFoundError:
            raise Http404
        return render(request, "notifications/unsubscribe_confirm.html", {
            "scope": "ticket",
            "ticket_reference": result["ticket_reference"],
        })

    # GET → show confirmation page
    return render(request, "notifications/unsubscribe_confirm.html", {
        "scope": "ticket_confirm",
        "token": token,
    })


@ratelimit(key="ip", rate="20/m", method=["GET", "POST"], block=True)
def unsubscribe_global_view(request, token):
    """Global unsubscribe via signed user ID token. No login required.

    GET  → show confirmation page with a button.
    POST → actually set the global_unsubscribe flag.
    """
    # Validate token on every request (GET and POST)
    try:
        raw_user_id = signing.loads(token, salt="global-unsubscribe", max_age=7_776_000)
        user_id = UUID(raw_user_id)
    except (signing.BadSignature, signing.SignatureExpired, ValueError):
        raise Http404

    if request.method == "POST":
        try:
            users_repo.set_global_unsubscribe(user_id, unsubscribed=True)
        except NotFoundError:
            raise Http404
        return render(request, "notifications/unsubscribe_confirm.html", {
            "scope": "global",
        })

    # GET → show confirmation page
    return render(request, "notifications/unsubscribe_confirm.html", {
        "scope": "global_confirm",
        "token": token,
    })


# ── Checklist Views ────────────────────────────────────────────────


def _render_checklists_partial(request, ticket):
    """Re-render the checklists partial for HTMX swap responses.

    Falls back to a full-page redirect when the request is a normal
    (non-HTMX) form POST — e.g. when the browser has a stale page
    loaded before the HTMX attributes were deployed.
    """
    if not request.headers.get("HX-Request"):
        return redirect("ticket_detail", ref=ticket.reference_number)
    checklists = checklists_repo.list_checklists(ticket.id)
    return render(request, "partials/_ticket_checklists.html", {
        "checklists": checklists,
        "ticket": ticket,
        "is_staff": True,
    })


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_POST
def checklist_add_view(request, ref):
    """Create a new checklist on a ticket."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404
    title = request.POST.get("title", "").strip() or "Checklist"
    checklists_repo.create_checklist(
        ticket_id=ticket.id, title=title, created_by_id=request.user.id,
    )
    return _render_checklists_partial(request, ticket)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_POST
def checklist_edit_view(request, ref, checklist_id):
    """Update a checklist's title."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
        checklists_repo.verify_checklist_ownership(checklist_id, ticket.id)
    except NotFoundError:
        raise Http404
    title = request.POST.get("title", "").strip()
    if not title:
        if not request.headers.get("HX-Request"):
            messages.error(request, "Title is required.")
            return redirect("ticket_detail", ref=ref)
        return HttpResponseBadRequest("Title is required.")
    try:
        checklists_repo.update_checklist(checklist_id, title=title)
    except NotFoundError:
        raise Http404
    return _render_checklists_partial(request, ticket)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_POST
def checklist_delete_view(request, ref, checklist_id):
    """Delete a checklist."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
        checklists_repo.verify_checklist_ownership(checklist_id, ticket.id)
    except NotFoundError:
        raise Http404
    try:
        checklists_repo.delete_checklist(checklist_id)
    except NotFoundError:
        raise Http404
    return _render_checklists_partial(request, ticket)


@login_required
@ratelimit(key="user", rate="60/m", method="POST", block=True)
@require_POST
def checklist_item_add_view(request, ref, checklist_id):
    """Add an item to a checklist."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
        checklists_repo.verify_checklist_ownership(checklist_id, ticket.id)
    except NotFoundError:
        raise Http404
    text = request.POST.get("text", "").strip()
    if not text:
        if not request.headers.get("HX-Request"):
            messages.error(request, "Item text is required.")
            return redirect("ticket_detail", ref=ref)
        return HttpResponseBadRequest("Item text is required.")
    try:
        checklists_repo.create_item(checklist_id=checklist_id, text=text)
    except NotFoundError:
        raise Http404
    return _render_checklists_partial(request, ticket)


@login_required
@ratelimit(key="user", rate="60/m", method="POST", block=True)
@require_POST
def checklist_item_edit_view(request, ref, checklist_id, item_id):
    """Edit a checklist item's text."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
        checklists_repo.verify_checklist_ownership(checklist_id, ticket.id)
    except NotFoundError:
        raise Http404
    text = request.POST.get("text", "").strip()
    if not text:
        if not request.headers.get("HX-Request"):
            messages.error(request, "Item text is required.")
            return redirect("ticket_detail", ref=ref)
        return HttpResponseBadRequest("Item text is required.")
    try:
        checklists_repo.update_item(item_id, text=text)
    except NotFoundError:
        raise Http404
    return _render_checklists_partial(request, ticket)


@login_required
@ratelimit(key="user", rate="120/m", method="POST", block=True)
@require_POST
def checklist_item_toggle_view(request, ref, checklist_id, item_id):
    """Toggle a checklist item's completion."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
        checklists_repo.verify_checklist_ownership(checklist_id, ticket.id)
    except NotFoundError:
        raise Http404
    try:
        checklists_repo.toggle_item(item_id, completed_by_id=request.user.id)
    except NotFoundError:
        raise Http404
    return _render_checklists_partial(request, ticket)


# ── Due Date Views ─────────────────────────────────────────────────


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_POST
def ticket_set_due_date_view(request, ref):
    """Set or clear a ticket's due date."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    date_str = request.POST.get("due_date", "").strip()
    old_due = ticket.due_date

    if date_str:
        try:
            parsed_date = dt_date.fromisoformat(date_str)
            new_due = dt_datetime.combine(parsed_date, dt_time(23, 59, 59), tzinfo=dt_tz.utc)
        except ValueError:
            messages.error(request, "Invalid date format.")
            return redirect("ticket_detail", ref=ref)
    else:
        new_due = None

    tickets_repo.update_ticket(ticket.id, {"due_date": new_due})

    action = "due_date_cleared" if new_due is None else "due_date_set"
    eventlog_repo.log_event(
        ticket_id=ticket.id,
        event=EventEntry(
            action=action,
            old_value=old_due.isoformat() if old_due else "",
            new_value=new_due.isoformat() if new_due else "",
        ),
        actor_id=request.user.id,
    )

    messages.success(request, "Due date updated." if new_due else "Due date cleared.")
    next_url = request.POST.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return HttpResponseRedirect(next_url)
    return redirect("ticket_detail", ref=ref)


# ── Label Views ────────────────────────────────────────────────────


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_POST
def ticket_label_add_view(request, ref):
    """Add a label to a ticket."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    label_id_str = request.POST.get("label_id", "").strip()
    if not label_id_str:
        messages.error(request, "No label selected.")
        return redirect("ticket_detail", ref=ref)

    try:
        label_id = UUID(label_id_str)
    except ValueError:
        messages.error(request, "Invalid label.")
        return redirect("ticket_detail", ref=ref)

    try:
        label = labels_repo.get_label(label_id)
    except NotFoundError:
        messages.error(request, "Label not found.")
        return redirect("ticket_detail", ref=ref)

    try:
        labels_repo.assign_label(
            ticket_id=ticket.id,
            label_id=label_id,
            assigned_by_id=request.user.id,
        )
    except ConflictError:
        messages.info(request, "Label already assigned.")
        return redirect("ticket_detail", ref=ref)

    eventlog_repo.log_event(
        ticket_id=ticket.id,
        event=EventEntry(action="label_added", new_value=label.name),
        actor_id=request.user.id,
    )
    messages.success(request, f"Label '{label.name}' added.")
    return redirect("ticket_detail", ref=ref)


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_POST
def ticket_label_remove_view(request, ref):
    """Remove a label from a ticket."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404

    label_id_str = request.POST.get("label_id", "").strip()
    try:
        label_id = UUID(label_id_str)
    except ValueError:
        messages.error(request, "Invalid label.")
        return redirect("ticket_detail", ref=ref)

    try:
        label = labels_repo.get_label(label_id)
    except NotFoundError:
        messages.error(request, "Label not found.")
        return redirect("ticket_detail", ref=ref)

    try:
        labels_repo.remove_label(ticket_id=ticket.id, label_id=label_id)
    except NotFoundError:
        messages.error(request, "Label not assigned to this ticket.")
        return redirect("ticket_detail", ref=ref)

    eventlog_repo.log_event(
        ticket_id=ticket.id,
        event=EventEntry(action="label_removed", old_value=label.name),
        actor_id=request.user.id,
    )
    messages.success(request, f"Label '{label.name}' removed.")
    return redirect("ticket_detail", ref=ref)


# ── Custom Field Views ─────────────────────────────────────────────


@login_required
@ratelimit(key="user", rate="30/m", method="POST", block=True)
@require_POST
def custom_field_value_set_view(request, ref, field_id):
    """Set a custom field value on a ticket."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        ticket = tickets_repo.get_ticket_by_ref(ref)
    except NotFoundError:
        raise Http404
    try:
        field = custom_fields_repo.get_field(field_id)
    except NotFoundError:
        raise Http404

    val_text = request.POST.get("value_text", "").strip()
    val_number = None
    val_date = None
    val_boolean = None

    if field.field_type == "number":
        try:
            val_number = float(request.POST.get("value_number", "").strip())
        except (ValueError, TypeError):
            val_number = None
    elif field.field_type == "checkbox":
        val_boolean = request.POST.get("value_boolean") == "on"
    elif field.field_type == "date":
        date_str = request.POST.get("value_date", "").strip()
        if date_str:
            try:
                val_date = dt_date.fromisoformat(date_str)
            except ValueError:
                pass
    elif field.field_type == "dropdown":
        val_text = request.POST.get("value_text", "").strip()

    custom_fields_repo.set_value(
        ticket_id=ticket.id,
        field_id=field_id,
        value_text=val_text,
        value_number=val_number,
        value_date=val_date,
        value_boolean=val_boolean,
        set_by_id=request.user.id,
    )
    eventlog_repo.log_event(
        ticket_id=ticket.id,
        event=EventEntry(action="custom_field_updated", new_value=field.name),
        actor_id=request.user.id,
    )
    messages.success(request, f"Field '{field.name}' updated.")
    return redirect("ticket_detail", ref=ref)
