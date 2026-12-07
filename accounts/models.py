import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models

from accounts.constants.roles import Role
from accounts.managers import UserManager


class User(AbstractUser):
    """
    Custom user model with email-based authentication.

    - UUID primary key (no sequential ID leaking).
    - Email is the login identifier (no username).
    - Organization FK for row-level data scoping.
    - Role determines access level and UI surface.
    """

    # Remove username field — we use email instead
    username = None

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField("email address", unique=True)
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)

    organization = models.ForeignKey(
        "tickets.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="members",
    )
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.END_USER,
    )
    is_org_admin = models.BooleanField(
        default=False,
        help_text="If True, user can see all tickets from their organization.",
    )

    # Ticket list display preferences
    hide_resolved = models.BooleanField(
        default=False,
        help_text="If True, resolved tickets are hidden from list/board views.",
    )
    hide_cancelled = models.BooleanField(
        default=False,
        help_text="If True, cancelled tickets are hidden from list/board views.",
    )
    hide_shipped = models.BooleanField(
        default=False,
        help_text="If True, shipped suggestions are hidden from the board.",
    )
    hide_declined = models.BooleanField(
        default=False,
        help_text="If True, declined suggestions are hidden from the board.",
    )

    # Email preferences
    global_unsubscribe = models.BooleanField(
        default=False,
        help_text="If True, user receives no email notifications at all.",
    )
    notification_preferences = models.JSONField(
        null=True,
        blank=True,
        default=None,
        help_text="Per-channel notification settings (Phase 2).",
    )

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    objects = UserManager()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.email})"

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()
