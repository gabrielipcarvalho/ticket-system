"""
Management command: check SLA compliance for open tickets.

Queries all open tickets, computes SLA status for each, and logs
breached/at-risk tickets. Intended to be run via cron.
"""

import logging

from django.core.management.base import BaseCommand
from django.utils import timezone

from tickets.constants.sla import SlaStatus
from tickets.repos import tickets_repo
from tickets.services.sla import compute_sla_summary

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Check SLA compliance for all open tickets and report breaches."

    def handle(self, *args, **options):
        now = timezone.now()
        tickets = tickets_repo.list_tickets_for_sla_check()

        breached_count = 0
        at_risk_count = 0
        on_track_count = 0

        for ticket in tickets:
            summary = compute_sla_summary(
                urgency=ticket.urgency,
                created_at=ticket.created_at,
                triaged_at=ticket.triaged_at,
                resolved_at=ticket.resolved_at,
                status=ticket.status,
                now=now,
            )

            ref = "TK-%08d" % ticket.reference_number
            overall = summary["overall"]

            if overall == SlaStatus.BREACHED:
                breached_count += 1
                logger.warning(
                    "SLA BREACHED: %s (urgency=%s, first_response=%s, resolution=%s)",
                    ref,
                    ticket.urgency,
                    summary["first_response"].value,
                    summary["resolution"].value,
                )
            elif overall == SlaStatus.AT_RISK:
                at_risk_count += 1
                logger.info(
                    "SLA AT RISK: %s (urgency=%s, first_response=%s, resolution=%s)",
                    ref,
                    ticket.urgency,
                    summary["first_response"].value,
                    summary["resolution"].value,
                )
            else:
                on_track_count += 1

        self.stdout.write(
            "SLA check complete: %d ticket(s) checked — "
            "%d breached, %d at risk, %d on track"
            % (len(tickets), breached_count, at_risk_count, on_track_count)
        )
