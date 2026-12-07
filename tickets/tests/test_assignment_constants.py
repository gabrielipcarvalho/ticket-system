"""Assignment constants smoke test."""

from tickets.constants.assignment import MAX_ASSIGNEES_PER_TICKET


def test_max_assignees_per_ticket_is_five():
    assert MAX_ASSIGNEES_PER_TICKET == 5
