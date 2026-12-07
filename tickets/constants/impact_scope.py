"""Impact scope — how many people are affected by a ticket.

User-declared at intake time. Feeds into AI triage as an urgency signal.
"""
from enum import StrEnum


class ImpactScope(StrEnum):
    ONE_PERSON = "one"
    SEVERAL_PEOPLE = "several"
    EVERYONE = "everyone"
    UNKNOWN = "unknown"


IMPACT_SCOPE_CHOICES: list[tuple[str, str]] = [
    (ImpactScope.ONE_PERSON.value, "One person"),
    (ImpactScope.SEVERAL_PEOPLE.value, "Several people"),
    (ImpactScope.EVERYONE.value, "Everyone"),
    (ImpactScope.UNKNOWN.value, "I'm not sure"),
]
