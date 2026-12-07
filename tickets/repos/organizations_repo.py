"""
Organization repository — operations on the Organization model.

All ORM access is encapsulated here. Callers receive only Pydantic DTOs.
"""

from __future__ import annotations

import logging
from uuid import UUID

from tickets.models import Organization
from tickets.repos.errors import NotFoundError
from tickets.repos.mappers import organization_to_dto
from tickets.types.repo_dto import OrganizationSummary

logger = logging.getLogger(__name__)


def get_organization(org_id: UUID) -> OrganizationSummary:
    """Fetch a single organization by primary key. Raises NotFoundError if missing."""
    try:
        org = Organization.objects.get(pk=org_id)
    except Organization.DoesNotExist:
        raise NotFoundError("Organization", str(org_id))
    return organization_to_dto(org)


def get_organization_by_slug(slug: str) -> OrganizationSummary:
    """Fetch a single organization by slug. Raises NotFoundError if missing."""
    try:
        org = Organization.objects.get(slug=slug)
    except Organization.DoesNotExist:
        raise NotFoundError("Organization", f"slug={slug}")
    return organization_to_dto(org)


def list_organizations(*, active_only: bool = True) -> list[OrganizationSummary]:
    """List organizations, optionally filtering to active-only."""
    qs = Organization.objects.all()
    if active_only:
        qs = qs.filter(is_active=True)
    return [organization_to_dto(o) for o in qs]


def get_or_create_organization(
    *, slug: str, name: str, tier: str, allowed_email_domains: list[str] | None = None,
) -> tuple[OrganizationSummary, bool]:
    """Return the org with `slug`, creating it if missing. Existing orgs are left unchanged
    except that any new `allowed_email_domains` are appended."""
    org, created = Organization.objects.get_or_create(
        slug=slug,
        defaults={"name": name, "tier": tier, "allowed_email_domains": allowed_email_domains or []},
    )
    if not created and allowed_email_domains:
        missing = [d for d in allowed_email_domains if d not in org.allowed_email_domains]
        if missing:
            org.allowed_email_domains = [*org.allowed_email_domains, *missing]
            org.save(update_fields=["allowed_email_domains", "updated_at"])
    return organization_to_dto(org), created
