"""
Pure service: classify a ticket (category, subcategory, urgency).

No I/O. No database. No Django ORM. Deterministic.
Urgency is computed from the CATEGORY_TREE urgency_range,
adjusted by impact scope and risk flags.
"""

from tickets.constants.categories import CATEGORY_TREE, get_urgency_bounds
from tickets.constants.urgency import (
    IMPACT_BUMP,
    RISK_FLAGS,
    URGENCY_ORDER,
    ImpactScope,
    Urgency,
    urgency_rank,
)
from tickets.types.dto import ClassificationResult, ClassifyInput, EventEntry
from tickets.types.errors import InvalidCategoryError


def classify(input: ClassifyInput) -> ClassificationResult:
    """
    Compute classification and urgency for a ticket.

    Returns a ClassificationResult with the final urgency.
    Raises InvalidCategoryError if category/subcategory is unknown.
    """
    urgency = compute_urgency(
        category=input.category,
        subcategory=input.subcategory,
        impact_scope=input.impact_scope,
        risk_flags=input.risk_flags,
    )

    return ClassificationResult(
        category=input.category,
        subcategory=input.subcategory,
        urgency=urgency,
        impact_scope=input.impact_scope,
        risk_flags=input.risk_flags,
    )


def compute_urgency(
    category: str,
    subcategory: str,
    impact_scope: str = "single_user",
    risk_flags: dict[str, bool] | None = None,
) -> str:
    """
    Compute urgency from category tree + impact + risk flags.

    Algorithm:
    1. Look up the subcategory's urgency_range (floor, ceiling).
    2. Start at the floor.
    3. Add bumps from impact scope.
    4. Add bumps from risk flags (each True flag = +1 rank).
    5. Clamp to the ceiling (or CRITICAL if risk flags push above).

    Returns the urgency value as a string.
    """
    # Validate category + subcategory
    bounds = get_urgency_bounds(category, subcategory)
    if bounds is None:
        raise InvalidCategoryError(category, subcategory)

    floor_urgency, ceiling_urgency = bounds
    floor_rank = urgency_rank(floor_urgency)
    ceiling_rank = urgency_rank(ceiling_urgency)

    # Start at floor
    current_rank = floor_rank

    # Impact bump (clamped to ceiling — impact alone cannot exceed ceiling)
    if risk_flags is None:
        risk_flags = {}

    try:
        scope = ImpactScope(impact_scope)
        current_rank += IMPACT_BUMP.get(scope, 0)
    except ValueError:
        pass  # Unknown scope — no bump

    current_rank = min(current_rank, ceiling_rank)

    # Risk flag bumps (can push above ceiling, up to CRITICAL)
    for flag_name in RISK_FLAGS:
        if risk_flags.get(flag_name, False):
            current_rank += 1

    # Final clamp to valid urgency range
    final_rank = max(0, min(current_rank, len(URGENCY_ORDER) - 1))

    return URGENCY_ORDER[final_rank].value


def make_classify_event(
    old_category: str,
    old_urgency: str,
    result: ClassificationResult,
    classification_method: str = "manual",
) -> EventEntry:
    """
    Produce an EventEntry describing a classification change.

    classification_method: "manual", "ai_accepted", "ai_modified"
    """
    return EventEntry(
        action="classified",
        old_value=f"{old_category}|{old_urgency}",
        new_value=f"{result.category}|{result.urgency}",
        metadata={"classification_method": classification_method},
    )
