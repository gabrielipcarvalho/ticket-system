"""Pure prompt builder for AI triage — no I/O, no Django imports."""

from tickets.constants.categories import CATEGORY_TREE, get_urgency_bounds
from tickets.constants.pathways import Pathway
from tickets.constants.urgency import Urgency, URGENCY_ORDER
from tickets.types.ai_triage_dto import AiTriageInput

PROMPT_VERSION = "1.0"


def build_system_prompt() -> str:
    """Generate the full system prompt with category reference and rules."""
    # Build category reference table
    categories = []
    for cat_key, cat_data in CATEGORY_TREE.items():
        subs = []
        for sub_key, sub_data in cat_data.get("subcategories", {}).items():
            floor, ceiling = sub_data["urgency_range"]
            subs.append(
                f"    - {sub_key}: {sub_data['label']} "
                f"(urgency: {floor.value}-{ceiling.value})"
            )
        categories.append(
            f"  {cat_key}: {cat_data['label']} (track: {cat_data['track']})\n"
            + "\n".join(subs)
        )

    category_ref = "\n".join(categories)

    pathways = "\n".join(f"  - {p.value}: {p.label}" for p in Pathway)
    urgencies = "\n".join(f"  - {u.value}: {u.label}" for u in Urgency)

    return f"""You are an IT support triage assistant for a software support portal.
Your job is to classify support tickets by analyzing the title, description, and context.

---CATEGORY REFERENCE---
{category_ref}

---URGENCY LEVELS---
{urgencies}

---PATHWAYS---
{pathways}

---RULES---
1. Choose the single most specific category and subcategory from the reference above.
2. Suggest urgency within the subcategory's urgency range unless risk factors push higher.
3. Urgency guidelines:
   - low: Minor inconvenience, workaround exists, affects few users.
   - medium: Noticeable issue causing friction (e.g. slow performance, UI glitches) but NOT breaking functionality. This is the DEFAULT for most tickets.
   - high: ONLY for issues that BREAK core functionality, block users from working, or cause data issues. Must be genuinely breaking, not just slow or annoying.
   - critical: ONLY for complete outages, data loss, security breaches, or revenue-stopping emergencies.
4. When in doubt between two levels, choose the LOWER one. Do NOT inflate urgency.
5. Provide clear reasoning explaining your classification choice.
6. List follow-up questions for any information gaps.
7. Provide a brief triage summary for the technician.

---OUTPUT FORMAT---
Respond with valid JSON only. Use this exact structure:
{{
  "classification": {{
    "category": "<category_key>",
    "subcategory": "<subcategory_key>",
    "urgency": "<low|medium|high|critical>",
    "confidence": <float 0.0-1.0>
  }},
  "reasoning": "<explanation of classification>",
  "follow_up_questions": [
    {{"gap": "<what info is missing>", "question": "<question to ask>"}}
  ],
  "triage_summary": "<brief summary for technician>"
}}

CONSTRAINTS:
- Only use category/subcategory keys from the reference table above.
- Urgency must be one of: low, medium, high, critical.
- Confidence is a float between 0.0 and 1.0.
- If you cannot determine a category, use the closest match with low confidence."""


def build_user_message(
    input: AiTriageInput,
    client_profile: str | None = None,
    max_description_chars: int = 4000,
) -> str:
    """Format ticket data for the user message."""
    desc = (
        input.description[:max_description_chars]
        if len(input.description) > max_description_chars
        else input.description
    )

    msg = f"""---TICKET DATA---
Pathway: {input.pathway}
Title: {input.title}
Description: {desc}"""

    if client_profile:
        msg += f"\n\n---CLIENT CONTEXT---\n{client_profile}"

    return msg


def adjust_confidence(
    result_confidence: float,
    urgency: str,
    category: str,
    subcategory: str,
    description_length: int,
) -> float:
    """Pure heuristic adjustments to the model's confidence score."""
    confidence = result_confidence

    # Boost if urgency falls within the subcategory's expected range
    bounds = get_urgency_bounds(category, subcategory)
    if bounds is not None:
        floor_rank = URGENCY_ORDER.index(bounds[0])
        ceiling_rank = URGENCY_ORDER.index(bounds[1])
        try:
            urgency_rank = URGENCY_ORDER.index(Urgency(urgency))
            if floor_rank <= urgency_rank <= ceiling_rank:
                confidence += 0.1
        except ValueError:
            pass

    # Cap confidence for very short descriptions
    if description_length < 50:
        confidence = min(confidence, 0.5)

    # Clamp to valid range
    return max(0.0, min(1.0, confidence))
