"""
User role definitions for the support portal.

Roles determine what a user can see and do:
- END_USER: Clients/prospects who submit and track their own tickets.
- STAFF: Technicians who triage, classify, and resolve tickets.
- ADMIN: Full access — user management, org management, system config.
"""

from django.db import models


class Role(models.TextChoices):
    END_USER = "end_user", "End User"
    STAFF = "staff", "Staff"
    ADMIN = "admin", "Admin"


# Roles that can be assigned tickets
ASSIGNABLE_ROLES = frozenset({Role.STAFF, Role.ADMIN})

# Roles with access to the staff dashboard
STAFF_ROLES = frozenset({Role.STAFF, Role.ADMIN})
