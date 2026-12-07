"""Integration tests for search functionality on staff queue and My Tickets."""

import pytest
from django.urls import reverse

from tickets.models import Ticket


def _create_ticket(
    user, *, title="Test ticket", description="Test description.",
    org=None, pathway="issue", urgency="medium", status="new",
):
    """Helper: create a ticket via the repo for test setup."""
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description=description,
        pathway=pathway,
        service_line="",
        status=status,
        urgency=urgency,
        requester_id=user.id,
        organization_id=org.id if org else user.organization_id,
        opened_on_behalf=False,
    )
    return tickets_repo.create_ticket(draft, actor_id=user.id)


@pytest.mark.django_db
class TestStaffQueueSearch:
    def test_search_by_title(self, staff_authenticated_client, user):
        _create_ticket(user, title="Printer jam on level 3")
        _create_ticket(user, title="VPN not connecting")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?q=Printer"
        )
        content = response.content.decode()
        assert "Printer jam on level 3" in content
        assert "VPN not connecting" not in content

    def test_search_by_description(self, staff_authenticated_client, user):
        _create_ticket(user, title="Generic title", description="The frobnicator is broken")
        _create_ticket(user, title="Another title", description="Everything is fine")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?q=frobnicator"
        )
        content = response.content.decode()
        assert "Generic title" in content
        assert "Another title" not in content

    def test_search_case_insensitive(self, staff_authenticated_client, user):
        _create_ticket(user, title="URGENT Server Down")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?q=urgent+server"
        )
        content = response.content.decode()
        assert "URGENT Server Down" in content

    def test_search_no_results_shows_message(self, staff_authenticated_client, user):
        _create_ticket(user, title="Some real ticket")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?q=nonexistentxyz"
        )
        content = response.content.decode()
        assert "No tickets found" in content
        assert "Clear filters" in content

    def test_search_empty_query_shows_all(self, staff_authenticated_client, user):
        _create_ticket(user, title="Ticket Alpha")
        _create_ticket(user, title="Ticket Beta")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?q="
        )
        content = response.content.decode()
        assert "Ticket Alpha" in content
        assert "Ticket Beta" in content

    def test_search_preserved_in_pagination(self, staff_authenticated_client, user):
        for i in range(27):
            _create_ticket(user, title=f"Searchable ticket {i}")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?q=Searchable"
        )
        content = response.content.decode()
        assert "q=Searchable" in content

    def test_search_requires_staff(self, authenticated_client):
        response = authenticated_client.get(
            reverse("staff_ticket_queue") + "?q=test"
        )
        assert response.status_code == 403


@pytest.mark.django_db
class TestMyTicketsSearch:
    def test_search_by_title(self, authenticated_client, user):
        _create_ticket(user, title="Broken monitor")
        _create_ticket(user, title="Need new keyboard")

        response = authenticated_client.get(
            reverse("ticket_list") + "?q=monitor"
        )
        content = response.content.decode()
        assert "Broken monitor" in content
        assert "Need new keyboard" not in content

    def test_empty_search_shows_all(self, authenticated_client, user):
        _create_ticket(user, title="Ticket One")
        _create_ticket(user, title="Ticket Two")

        response = authenticated_client.get(
            reverse("ticket_list") + "?q="
        )
        content = response.content.decode()
        assert "Ticket One" in content
        assert "Ticket Two" in content

    def test_no_results_message(self, authenticated_client, user):
        _create_ticket(user, title="Real ticket")

        response = authenticated_client.get(
            reverse("ticket_list") + "?q=nonexistentstuff"
        )
        content = response.content.decode()
        assert "No tickets found" in content
        assert "Clear filters" in content

    def test_respects_visibility(self, authenticated_client, user, second_org_user):
        _create_ticket(user, title="My visible ticket")
        _create_ticket(second_org_user, title="My visible ticket elsewhere")

        response = authenticated_client.get(
            reverse("ticket_list") + "?q=visible"
        )
        content = response.content.decode()
        assert "My visible ticket" in content
        assert "elsewhere" not in content


@pytest.mark.django_db
class TestMultiColumnSearch:
    def test_search_by_ref_number_with_prefix(self, staff_authenticated_client, user):
        ticket = _create_ticket(user, title="Ref search target")
        ref_str = f"TK-{ticket.reference_number:08d}"

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + f"?q={ref_str}"
        )
        content = response.content.decode()
        assert "Ref search target" in content

    def test_search_by_ref_number_digits_only(self, staff_authenticated_client, user):
        ticket = _create_ticket(user, title="Digits search target")
        ref_digits = str(ticket.reference_number)

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + f"?q={ref_digits}"
        )
        content = response.content.decode()
        assert "Digits search target" in content

    def test_search_by_status(self, staff_authenticated_client, user):
        _create_ticket(user, title="Triaged ticket", status="triaged")
        _create_ticket(user, title="New ticket", status="new")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?q=triaged"
        )
        content = response.content.decode()
        assert "Triaged ticket" in content

    def test_search_by_urgency(self, staff_authenticated_client, user):
        _create_ticket(user, title="Critical issue", urgency="critical")
        _create_ticket(user, title="Low issue", urgency="low")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?q=critical"
        )
        content = response.content.decode()
        assert "Critical issue" in content

    def test_search_by_requester_name(self, staff_authenticated_client, user):
        _create_ticket(user, title="Alice ticket")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?q=Alice"
        )
        content = response.content.decode()
        assert "Alice ticket" in content

    def test_search_by_org_name(self, staff_authenticated_client, user, org):
        _create_ticket(user, title="Org ticket")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + f"?q={org.name}"
        )
        content = response.content.decode()
        assert "Org ticket" in content
