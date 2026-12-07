"""
Mention parser — extracts user IDs from @mention syntax in comment bodies.

Pure service — ZERO Django imports. Imports only from tickets/constants/.
"""

from uuid import UUID

from tickets.constants.mentions import MENTION_PATTERN


def extract_mention_ids(body: str) -> list[UUID]:
    """
    Extract unique user UUIDs from @[Name](uuid) mentions in the body.

    Returns a deduplicated list preserving first-occurrence order.
    Invalid UUIDs are silently skipped.
    """
    if not body:
        return []

    seen: set[UUID] = set()
    result: list[UUID] = []

    for match in MENTION_PATTERN.finditer(body):
        raw_id = match.group(2)
        try:
            user_id = UUID(raw_id)
        except ValueError:
            continue
        if user_id not in seen:
            seen.add(user_id)
            result.append(user_id)

    return result
