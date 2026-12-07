"""
Urgency level definitions.

Urgency is computed by the classify service based on:
  - Category + subcategory (each has an urgency_range in CATEGORY_TREE)
  - Impact scope (single user, team, department, organization-wide)
  - Risk flags (data loss, security, revenue impact, compliance)

The urgency_range on each subcategory defines the floor and ceiling.
Impact and risk flags push the value within (or above) that range.
"""

from django.db import models


class Urgency(models.TextChoices):
    UNSET = "unset", "Unset"
    LOW = "low", "Low"
    MEDIUM = "medium", "Medium"
    HIGH = "high", "High"
    CRITICAL = "critical", "Critical"


# Ordered list for comparison (index = severity rank)
URGENCY_ORDER: list[Urgency] = [
    Urgency.LOW,
    Urgency.MEDIUM,
    Urgency.HIGH,
    Urgency.CRITICAL,
]


def urgency_rank(u: Urgency) -> int:
    """Return 0-based severity rank. Higher = more urgent."""
    return URGENCY_ORDER.index(u)


class ImpactScope(models.TextChoices):
    """How many people are affected by this issue."""
    SINGLE_USER = "single_user", "Single User"
    TEAM = "team", "Team"
    DEPARTMENT = "department", "Department"
    ORGANIZATION = "organization", "Organization-wide"


# Impact scope → urgency bump (number of ranks to add)
IMPACT_BUMP: dict[ImpactScope, int] = {
    ImpactScope.SINGLE_USER: 0,
    ImpactScope.TEAM: 0,
    ImpactScope.DEPARTMENT: 1,
    ImpactScope.ORGANIZATION: 1,
}

# Risk flags — each True flag adds 1 urgency rank
RISK_FLAGS = [
    "data_loss_risk",
    "security_risk",
    "revenue_impact",
    "compliance_risk",
]
