"""
Organization tier definitions for multi-client SaaS model.

Tiers determine service scope and feature availability:
- CLIENT: Paying client with a signed contract. Full support scope
  (Product Support + General IT if contracted).
- PROSPECT: Potential client in sales pipeline. Product
  Support only; General IT categories hidden.
- DEMO: Demo/trial user exploring the platform. Limited support,
  could become a sales lead.
- INDIVIDUAL: Person not associated with any organization (e.g.,
  direct product user). Product Support only.
"""

from django.db import models


class OrganizationTier(models.TextChoices):
    CLIENT = "client", "Client"
    PROSPECT = "prospect", "Prospect"
    DEMO = "demo", "Demo"
    INDIVIDUAL = "individual", "Individual"


# Tiers that have access to General IT support categories
GENERAL_IT_ELIGIBLE_TIERS = frozenset({OrganizationTier.CLIENT})
