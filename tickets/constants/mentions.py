"""
Mention pattern constants for @mention parsing in comments.

Pure constants — no Django imports.
"""

import re

# Pattern: @[Display Name](uuid)
# Captures: group 1 = display name, group 2 = UUID
MENTION_PATTERN = re.compile(
    r"@\[([^\]]+)\]\(([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\)",
    re.IGNORECASE,
)
