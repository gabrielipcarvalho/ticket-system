import uuid

from django.conf import settings
from django.db import models

from tickets.constants.categories import CATEGORY_CHOICES
from tickets.constants.comment_types import CommentType
from tickets.constants.impact_scope import IMPACT_SCOPE_CHOICES
from tickets.constants.organization_tiers import OrganizationTier
from tickets.constants.pathways import Pathway
from tickets.constants.service_lines import ServiceLine
from tickets.constants.status import TicketStatus
from tickets.constants.urgency import Urgency


class Organization(models.Model):
    """
    A client organization in the multi-client SaaS model.

    Row-level scoping: every Ticket and User links to an Organization.
    The client_profile field stores freeform service agreement rules
    that the AI triage system uses for scope validation.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True)
    logo = models.ImageField(upload_to="org_logos/", null=True, blank=True)

    tier = models.CharField(
        max_length=20,
        choices=OrganizationTier.choices,
        default=OrganizationTier.PROSPECT,
    )

    client_profile = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Freeform service agreement rules and context. "
            "Injected into AI triage prompts for scope checking."
        ),
    )

    allowed_email_domains = models.JSONField(
        default=list,
        blank=True,
        help_text="List of email domains for auto-association (e.g., ['acme.example.org']).",
    )

    product_instance_url = models.URLField(
        null=True,
        blank=True,
        help_text="URL of this client's product instance (optional; reserved for future SSO).",
    )

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.get_tier_display()})"


class Ticket(models.Model):
    """
    Core ticket entity — the central domain object.

    Business rules:
    - Created by end users via 4 intake pathways.
    - Category + subcategory from the two-track CATEGORY_TREE.
    - Urgency computed by the classify service (pure function).
    - Status transitions enforced by the transition service.
    - ai_triage stores AI classification suggestions (populated in M6).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Human-readable reference (auto-generated, e.g., TK-00042)
    reference_number = models.PositiveIntegerField(unique=True, editable=False)

    title = models.CharField(max_length=300)
    description = models.TextField()

    pathway = models.CharField(
        max_length=20,
        choices=Pathway.choices,
    )
    service_line = models.CharField(
        max_length=30,
        choices=ServiceLine.choices,
        blank=True,
        default="",
        help_text="Service line: product or it_general. Empty for orgs not in SERVICE_LINE_ORG_SLUGS.",
    )
    category = models.CharField(
        max_length=50,
        choices=CATEGORY_CHOICES,
        blank=True,
        default="",
    )
    subcategory = models.CharField(
        max_length=50,
        blank=True,
        default="",
    )
    subcategory_detail = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="Free-text description when subcategory is 'other'.",
    )

    # Intake v2 — structured context fields (all permissive at DB level;
    # strictness enforced at DTO/form layer for backward compatibility).
    affected_person = models.CharField(max_length=500, blank=True, default="")
    desired_outcome = models.TextField(blank=True, default="")
    already_tried = models.TextField(blank=True, default="")
    impact_scope = models.CharField(
        max_length=16,
        choices=IMPACT_SCOPE_CHOICES,
        blank=True,
        default="",
    )
    source_url = models.CharField(max_length=2048, blank=True, default="")

    status = models.CharField(
        max_length=20,
        choices=TicketStatus.choices,
        default=TicketStatus.NEW,
    )
    urgency = models.CharField(
        max_length=20,
        choices=Urgency.choices,
        default=Urgency.UNSET,
    )

    # People
    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_tickets",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tickets",
        help_text="Denormalized from requester for query performance.",
    )
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_tickets",
    )

    opened_on_behalf = models.BooleanField(
        default=False,
        help_text="True if a staff member opened this on behalf of a client.",
    )

    class ResolutionType(models.TextChoices):
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    resolution_type = models.CharField(
        max_length=20,
        choices=ResolutionType.choices,
        blank=True,
        default="",
        help_text="How the ticket was resolved: completed (normal) or cancelled.",
    )

    # AI Triage (populated in M6; nullable until then)
    ai_triage = models.JSONField(
        null=True,
        blank=True,
        default=None,
        help_text=(
            "AI classification output: suggested category, urgency, "
            "assignee, confidence score, reasoning."
        ),
    )

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    triaged_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    due_date = models.DateTimeField(null=True, blank=True, help_text="Target completion date.")

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "-created_at"]),
            models.Index(fields=["organization", "-created_at"]),
            models.Index(fields=["assignee", "status"]),
            models.Index(fields=["requester", "-created_at"]),
            models.Index(fields=["due_date", "status"]),
        ]

    def __str__(self):
        return f"TK-{self.reference_number:08d}: {self.title[:60]}"

    @property
    def ref(self) -> str:
        """Human-readable reference like TK-48291057."""
        return f"TK-{self.reference_number:08d}"


class TicketParticipant(models.Model):
    """
    CC/collaborator on a ticket.

    Supports unregistered users (email-only, null user FK).
    When an unregistered participant signs up, link them via email match.
    notification_token enables per-ticket unsubscribe links.
    """

    class ParticipantRole(models.TextChoices):
        CC = "cc", "CC"
        COLLABORATOR = "collaborator", "Collaborator"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name="participants",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ticket_participations",
    )
    email = models.EmailField()

    role = models.CharField(
        max_length=20,
        choices=ParticipantRole.choices,
        default=ParticipantRole.CC,
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )

    is_active = models.BooleanField(
        default=True,
        help_text="Per-ticket opt-out (unsubscribe from this ticket).",
    )
    notification_token = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        help_text="Token for per-ticket unsubscribe link.",
    )
    is_bcc = models.BooleanField(
        default=False,
        help_text="BCC'd participants are invisible to clients in the CC list.",
    )
    last_viewed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Last time this participant viewed the ticket detail page.",
    )

    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "email"],
                name="unique_participant_per_ticket",
            ),
        ]
        ordering = ["added_at"]

    def __str__(self):
        return f"{self.email} on {self.ticket.ref}"


class Comment(models.Model):
    """
    A comment on a ticket — public, internal, on-behalf, or resolution.

    Markdown body is rendered to HTML on save and cached in body_rendered.
    Sequence numbers are assigned per-ticket in the repo layer.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name="comments",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="comments",
    )

    comment_type = models.CharField(
        max_length=20,
        choices=CommentType.choices,
        default=CommentType.PUBLIC,
    )

    body = models.TextField(help_text="Raw Markdown content (max 50k chars).")
    body_rendered = models.TextField(
        blank=True,
        default="",
        help_text="Cached HTML output from Markdown rendering.",
    )

    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="replies",
        help_text="Parent comment for flat threading (one level only).",
    )

    sequence_number = models.PositiveIntegerField(
        help_text="Per-ticket public sequence (public, on_behalf, resolution).",
    )
    internal_sequence_number = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Separate counter for internal notes.",
    )
    timeline_side = models.CharField(
        max_length=5,
        null=True,
        blank=True,
        help_text="For operator-internal tickets: 'left' or 'right'.",
    )

    is_deleted = models.BooleanField(default=False)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    deleted_by_role = models.CharField(
        max_length=20,
        blank=True,
        default="",
        help_text="Logical role of the deleter: end_user, org_admin, staff, admin.",
    )
    deleted_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["ticket", "created_at"]),
            models.Index(fields=["ticket", "comment_type", "created_at"]),
        ]

    def __str__(self):
        return f"Comment #{self.sequence_number} on {self.ticket_id}"


class CommentVersion(models.Model):
    """
    Version history for comment edits.

    Created BEFORE updating the comment body — stores the old text.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    comment = models.ForeignKey(
        Comment,
        on_delete=models.CASCADE,
        related_name="versions",
    )
    version_number = models.PositiveIntegerField()
    body = models.TextField(help_text="Raw Markdown of the previous version.")
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    edited_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["version_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["comment", "version_number"],
                name="unique_comment_version",
            ),
        ]

    def __str__(self):
        return f"Version {self.version_number} of Comment {self.comment_id}"


class CommentAttachment(models.Model):
    """File attachment on a comment (max 10 per comment, 25MB each)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    comment = models.ForeignKey(
        Comment,
        on_delete=models.CASCADE,
        related_name="attachments",
    )
    file_key = models.CharField(
        max_length=500,
        help_text="Storage path (e.g. comments/{ticket_id}/{comment_id}/{filename}).",
    )
    filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size_bytes = models.PositiveIntegerField()

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.filename} on Comment {self.comment_id}"


class CommentMention(models.Model):
    """
    Tracks @mentions in comments.

    Populated when a comment is saved — parsed from the Markdown body.
    Used by notification dispatch to identify mentioned users.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    comment = models.ForeignKey(
        Comment,
        on_delete=models.CASCADE,
        related_name="mentions",
    )
    mentioned_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="comment_mentions",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["comment", "mentioned_user"],
                name="unique_comment_mention",
            ),
        ]

    def __str__(self):
        return f"Mention of {self.mentioned_user_id} in Comment {self.comment_id}"


class DescriptionVersion(models.Model):
    """
    Version history for ticket description edits.

    Created BEFORE updating the ticket description — stores the old text.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name="description_versions",
    )
    version_number = models.PositiveIntegerField()
    body = models.TextField(help_text="Previous description text.")
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    edited_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["version_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "version_number"],
                name="unique_description_version",
            ),
        ]

    def __str__(self):
        return f"Description v{self.version_number} of {self.ticket_id}"


class Attachment(models.Model):
    """
    File attachment on a ticket.

    We store only the Supabase Storage key — not the file itself.
    Signed URLs are generated on demand by the storage adapter.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name="attachments",
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )

    filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100, blank=True, default="")
    supabase_key = models.CharField(
        max_length=500,
        help_text="Object key in Supabase Storage bucket.",
    )
    size_bytes = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.filename} ({self.ticket.ref})"


class EventLog(models.Model):
    """
    Immutable audit trail for every ticket state change.

    Actions include: created, classified, transitioned, assigned,
    comment_added, attachment_added, participant_added, etc.
    The metadata JSONField stores classification_method
    ("ai_accepted", "ai_modified", "manual") and other context.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name="events",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="User who triggered this event (null for system events).",
    )

    action = models.CharField(
        max_length=50,
        help_text="Event type: created, classified, transitioned, assigned, etc.",
    )
    old_value = models.CharField(max_length=255, blank=True, default="")
    new_value = models.CharField(max_length=255, blank=True, default="")

    metadata = models.JSONField(
        null=True,
        blank=True,
        default=None,
        help_text="Additional context (e.g., classification_method, AI confidence).",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["ticket", "created_at"]),
        ]

    def __str__(self):
        return f"[{self.action}] {self.ticket.ref} @ {self.created_at}"


class TicketLabel(models.Model):
    """A coloured tag that can be applied to tickets."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=50)
    colour = models.CharField(max_length=7, default="#8b5cf6")
    description = models.CharField(max_length=200, blank=True, default="")
    organization = models.ForeignKey(
        "Organization",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="labels",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["name", "organization"],
                name="unique_label_name_per_org",
            ),
            models.UniqueConstraint(
                fields=["name"],
                condition=models.Q(organization__isnull=True),
                name="unique_global_label_name",
            ),
        ]

    def __str__(self):
        return self.name


class TicketLabelAssignment(models.Model):
    """M2M linking tickets to labels with audit fields."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket = models.ForeignKey(
        "Ticket",
        on_delete=models.CASCADE,
        related_name="label_assignments",
    )
    label = models.ForeignKey(
        "TicketLabel",
        on_delete=models.CASCADE,
        related_name="ticket_assignments",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "label"],
                name="unique_label_per_ticket",
            ),
        ]
        indexes = [
            models.Index(fields=["ticket", "assigned_at"]),
            models.Index(fields=["label"]),
        ]

    def __str__(self):
        return f"{self.label.name} on ticket {self.ticket_id}"


class TicketAssignee(models.Model):
    """M2M junction linking tickets to staff/admin assignees.

    `assigned_at` deliberately uses bare DateTimeField (NOT auto_now_add) so the migration
    backfill can preserve each ticket's legacy `Ticket.updated_at` as the historical
    assignment time. The repo (Phase 5) sets `assigned_at=timezone.now()` explicitly.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket = models.ForeignKey(
        "Ticket",
        on_delete=models.CASCADE,
        related_name="assignee_assignments",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="ticket_assignments",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    assigned_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "user"],
                name="unique_assignee_per_ticket",
            ),
        ]
        indexes = [
            models.Index(fields=["ticket", "assigned_at"]),
            models.Index(fields=["user", "assigned_at"]),
        ]
        ordering = ["assigned_at"]

    def __str__(self):
        return f"{self.user_id} on ticket {self.ticket_id}"


class TicketChecklist(models.Model):
    """A named checklist on a ticket."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket = models.ForeignKey("Ticket", on_delete=models.CASCADE, related_name="checklists")
    title = models.CharField(max_length=200, default="Checklist")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "created_at"]
        indexes = [
            models.Index(fields=["ticket", "position"]),
        ]

    def __str__(self):
        return f"{self.title} on {self.ticket_id}"


class ChecklistItem(models.Model):
    """A single item within a checklist."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    checklist = models.ForeignKey("TicketChecklist", on_delete=models.CASCADE, related_name="items")
    text = models.CharField(max_length=500)
    is_completed = models.BooleanField(default=False)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "created_at"]
        indexes = [
            models.Index(fields=["checklist", "position"]),
        ]

    def __str__(self):
        return f"{'[x]' if self.is_completed else '[ ]'} {self.text}"


class FieldType(models.TextChoices):
    TEXT = "text", "Text"
    NUMBER = "number", "Number"
    DROPDOWN = "dropdown", "Dropdown"
    CHECKBOX = "checkbox", "Checkbox"
    DATE = "date", "Date"


class TicketCustomField(models.Model):
    """A custom field definition — created by staff/admin."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    field_type = models.CharField(max_length=20, choices=FieldType.choices)
    description = models.CharField(max_length=300, blank=True, default="")
    options = models.JSONField(null=True, blank=True, default=None)
    is_required = models.BooleanField(default=False)
    show_on_card = models.BooleanField(default=False)
    is_filterable = models.BooleanField(default=False)
    organization = models.ForeignKey(
        "Organization",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="custom_fields",
    )
    position = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["name", "organization"],
                name="unique_custom_field_name_per_org",
            ),
            models.UniqueConstraint(
                fields=["name"],
                condition=models.Q(organization__isnull=True),
                name="unique_global_custom_field_name",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.field_type})"


class TicketCustomFieldValue(models.Model):
    """A custom field value for a specific ticket."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket = models.ForeignKey("Ticket", on_delete=models.CASCADE, related_name="custom_values")
    field = models.ForeignKey("TicketCustomField", on_delete=models.CASCADE, related_name="values")
    value_text = models.TextField(blank=True, default="")
    value_number = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    value_date = models.DateTimeField(null=True, blank=True)
    value_boolean = models.BooleanField(null=True, blank=True)
    set_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "field"],
                name="unique_custom_value_per_ticket_field",
            ),
        ]
        indexes = [
            models.Index(fields=["ticket", "field"]),
            models.Index(fields=["field", "value_text"]),
        ]

    def __str__(self):
        return f"{self.field.name} = {self.display_value}"

    @property
    def display_value(self) -> str:
        if self.field.field_type == "checkbox":
            return "Yes" if self.value_boolean else "No"
        if self.field.field_type == "number" and self.value_number is not None:
            return str(self.value_number)
        if self.field.field_type == "date" and self.value_date:
            return self.value_date.strftime("%Y-%m-%d")
        return self.value_text or ""


class Suggestion(models.Model):
    """Cross-client feedback entity — not a ticket subtype."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reference_number = models.PositiveIntegerField(unique=True, editable=False)

    title = models.CharField(max_length=300)
    body = models.TextField(help_text="Raw Markdown content (max 50k chars).")
    body_rendered = models.TextField(
        blank=True,
        default="",
        help_text="Cached sanitized HTML output.",
    )

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        PLANNING = "planning", "Planning"
        IN_PROGRESS = "in_progress", "In Progress"
        SHIPPED = "shipped", "Shipped"
        DECLINED = "declined", "Declined"

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.OPEN,
    )

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="suggestions",
    )
    author_organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="suggestions",
    )

    is_deleted = models.BooleanField(default=False)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    deleted_by_role = models.CharField(
        max_length=20,
        blank=True,
        default="",
        help_text="Logical role of the deleter: org_admin, staff, admin.",
    )
    deleted_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "-created_at"]),
            models.Index(fields=["author", "-created_at"]),
            models.Index(fields=["author_organization", "-created_at"]),
            models.Index(fields=["is_deleted", "-created_at"]),
        ]

    def __str__(self):
        return f"SG-{self.reference_number:08d}: {self.title[:60]}"

    @property
    def ref(self) -> str:
        return f"SG-{self.reference_number:08d}"


class SuggestionVote(models.Model):
    """One-per-user global vote. Constraint enforced at DB level."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    suggestion = models.ForeignKey(
        Suggestion,
        on_delete=models.CASCADE,
        related_name="votes",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="suggestion_votes",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user"], name="unique_vote_per_user"),
        ]
        indexes = [
            models.Index(fields=["suggestion"]),
        ]


class SuggestionComment(models.Model):
    """Comment on a suggestion. Public only (no internal notes)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    suggestion = models.ForeignKey(
        Suggestion,
        on_delete=models.CASCADE,
        related_name="comments",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="suggestion_comments",
    )

    body = models.TextField(help_text="Raw Markdown (max 50k chars).")
    body_rendered = models.TextField(blank=True, default="")

    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="replies",
        help_text="Parent comment for flat threading (one level).",
    )

    sequence_number = models.PositiveIntegerField()
    timeline_side = models.CharField(
        max_length=5,
        null=True,
        blank=True,
        help_text="'left' for operator staff, 'right' for client org_admins.",
    )

    is_deleted = models.BooleanField(default=False)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    deleted_by_role = models.CharField(max_length=20, blank=True, default="")
    deleted_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sequence_number"]
        indexes = [
            models.Index(fields=["suggestion", "sequence_number"]),
            models.Index(fields=["suggestion", "created_at"]),
        ]


class SuggestionCommentVersion(models.Model):
    """Version history for suggestion comment edits."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    comment = models.ForeignKey(
        SuggestionComment,
        on_delete=models.CASCADE,
        related_name="versions",
    )
    version_number = models.PositiveIntegerField()
    body = models.TextField()
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    edited_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["version_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["comment", "version_number"],
                name="unique_suggestion_comment_version",
            ),
        ]


class SuggestionCommentAttachment(models.Model):
    """File attachment on a suggestion comment (max 10, 25MB each)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    comment = models.ForeignKey(
        SuggestionComment,
        on_delete=models.CASCADE,
        related_name="attachments",
    )
    file_key = models.CharField(max_length=500)
    filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size_bytes = models.PositiveIntegerField()

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class SuggestionAttachment(models.Model):
    """File attachment on the suggestion itself (at creation time)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    suggestion = models.ForeignKey(
        Suggestion,
        on_delete=models.CASCADE,
        related_name="attachments",
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100, blank=True, default="")
    supabase_key = models.CharField(max_length=500)
    size_bytes = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class SuggestionEvent(models.Model):
    """Immutable audit trail for suggestion state changes."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    suggestion = models.ForeignKey(
        Suggestion,
        on_delete=models.CASCADE,
        related_name="events",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    action = models.CharField(
        max_length=50,
        help_text=(
            "Event type: created, edited, status_changed, voted, vote_moved, "
            "unvoted, comment_added, comment_edited, comment_deleted, deleted"
        ),
    )
    old_value = models.CharField(max_length=255, blank=True, default="")
    new_value = models.CharField(max_length=255, blank=True, default="")
    metadata = models.JSONField(null=True, blank=True, default=None)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["suggestion", "created_at"]),
        ]


class SuggestionDescriptionVersion(models.Model):
    """Version history for suggestion body edits."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    suggestion = models.ForeignKey(
        Suggestion,
        on_delete=models.CASCADE,
        related_name="description_versions",
    )
    version_number = models.PositiveIntegerField()
    body = models.TextField()
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    edited_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["version_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["suggestion", "version_number"],
                name="unique_suggestion_description_version",
            ),
        ]
