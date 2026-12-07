"""
Pure service: create a ticket draft from validated input.

No I/O. No database. No Django ORM. Deterministic.
The imperative shell (views) calls this, then persists via repos.
"""

from tickets.constants.pathways import Pathway
from tickets.constants.status import TicketStatus
from tickets.constants.urgency import Urgency
from tickets.types.dto import CreateTicketInput, TicketDraft
from tickets.types.errors import InvalidInputError, UnsupportedPathwayError


def create_ticket(input: CreateTicketInput) -> TicketDraft:
    """
    Validate and normalize a ticket creation request.

    Returns a TicketDraft ready for persistence.
    Raises InvalidInputError or UnsupportedPathwayError on bad input.
    """
    # Validate pathway
    valid_pathways = {p.value for p in Pathway}
    if input.pathway not in valid_pathways:
        raise UnsupportedPathwayError(input.pathway)

    # Determine default urgency based on pathway
    default_urgency = _default_urgency_for_pathway(input.pathway)

    return TicketDraft(
        title=input.title,
        description=input.description,
        pathway=input.pathway,
        status=TicketStatus.NEW.value,
        urgency=default_urgency,
        requester_id=input.requester_id,
        organization_id=input.organization_id,
        opened_on_behalf=input.opened_on_behalf,
        service_line=input.service_line,
        affected_person=input.affected_person,
        desired_outcome=input.desired_outcome,
        already_tried=input.already_tried,
        impact_scope=input.impact_scope,
        source_url=input.source_url,
    )


def _default_urgency_for_pathway(pathway: str) -> str:
    """
    Return a sensible default urgency for unclassified tickets.

    All pathways default to UNSET — urgency is assigned during triage.
    The classify service will set the real urgency once category is set.
    """
    return Urgency.UNSET.value
