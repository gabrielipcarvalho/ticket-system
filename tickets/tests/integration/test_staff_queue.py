import pytest
from django.urls import reverse


def _create_ticket(
    user, *, title="Test ticket", org=None, status="new",
    urgency="medium", pathway="issue",
):
    """Helper to create a ticket via the ORM for test setup."""
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description="Test description for queue tests.",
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
class TestStaffQueueAccess:
    def test_requires_login(self, client):
        response = client.get(reverse("staff_ticket_queue"))
        assert response.status_code == 302
        assert "/accounts/login/" in response.url

    def test_end_user_gets_403(self, authenticated_client):
        response = authenticated_client.get(reverse("staff_ticket_queue"))
        assert response.status_code == 403

    def test_staff_can_access(self, staff_authenticated_client):
        response = staff_authenticated_client.get(reverse("staff_ticket_queue"))
        assert response.status_code == 200

    def test_admin_can_access(self, admin_authenticated_client):
        response = admin_authenticated_client.get(reverse("staff_ticket_queue"))
        assert response.status_code == 200

    def test_client_manager_can_access(self, client, client_manager_user):
        client.force_login(client_manager_user)
        response = client.get(reverse("staff_ticket_queue"))
        assert response.status_code == 200


@pytest.mark.django_db
class TestStaffQueueContent:
    def test_shows_all_tickets(self, staff_authenticated_client, user):
        ticket = _create_ticket(user, title="Visible to staff")
        response = staff_authenticated_client.get(reverse("staff_ticket_queue"))
        content = response.content.decode()
        assert "Visible to staff" in content
        assert f"TK-{ticket.reference_number:08d}" in content

    def test_empty_state(self, staff_authenticated_client):
        response = staff_authenticated_client.get(reverse("staff_ticket_queue"))
        content = response.content.decode()
        assert "No tickets found" in content

    def test_pagination(self, staff_authenticated_client, user):
        for i in range(27):
            _create_ticket(user, title=f"Paginated ticket {i}")

        response = staff_authenticated_client.get(reverse("staff_ticket_queue"))
        content = response.content.decode()
        assert "Page 1 of 2" in content
        assert "Next" in content

        response_p2 = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?page=2"
        )
        content_p2 = response_p2.content.decode()
        assert "Page 2 of 2" in content_p2
        assert "Previous" in content_p2


@pytest.mark.django_db
class TestStaffQueueSorting:
    def test_default_order_is_newest_first(self, staff_authenticated_client, user):
        t1 = _create_ticket(user, title="First created")
        t2 = _create_ticket(user, title="Second created")

        response = staff_authenticated_client.get(reverse("staff_ticket_queue"))
        content = response.content.decode()
        pos_first = content.index("First created")
        pos_second = content.index("Second created")
        assert pos_second < pos_first  # newest first

    def test_sort_by_status_asc(self, staff_authenticated_client, user):
        _create_ticket(user, title="Triaged ticket", status="triaged")
        _create_ticket(user, title="New ticket", status="new")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?ordering=status"
        )
        content = response.content.decode()
        assert response.status_code == 200
        assert "New ticket" in content
        assert "Triaged ticket" in content

    def test_sort_by_status_desc(self, staff_authenticated_client, user):
        _create_ticket(user, title="Triaged ticket", status="triaged")
        _create_ticket(user, title="New ticket", status="new")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?ordering=-status"
        )
        assert response.status_code == 200
        content = response.content.decode()
        assert "Triaged ticket" in content

    def test_invalid_ordering_fallback(self, staff_authenticated_client, user):
        _create_ticket(user, title="Fallback ticket")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?ordering=evil_field"
        )
        assert response.status_code == 200
        content = response.content.decode()
        assert "Fallback ticket" in content


@pytest.mark.django_db
class TestStaffQueueFiltering:
    def test_filter_by_status(self, staff_authenticated_client, user):
        _create_ticket(user, title="New one", status="new")
        _create_ticket(user, title="Triaged one", status="triaged")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?status=new"
        )
        content = response.content.decode()
        assert "New one" in content
        assert "Triaged one" not in content

    def test_filter_by_urgency(self, staff_authenticated_client, user):
        _create_ticket(user, title="Critical one", urgency="critical")
        _create_ticket(user, title="Low one", urgency="low")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?urgency=critical"
        )
        content = response.content.decode()
        assert "Critical one" in content
        assert "Low one" not in content

    def test_combined_filter_and_search(self, staff_authenticated_client, user):
        _create_ticket(user, title="Urgent printer", urgency="critical")
        _create_ticket(user, title="Low printer", urgency="low")
        _create_ticket(user, title="Critical monitor", urgency="critical")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?q=printer&urgency=critical"
        )
        content = response.content.decode()
        assert "Urgent printer" in content
        assert "Low printer" not in content
        assert "Critical monitor" not in content

    def test_invalid_filter_ignored(self, staff_authenticated_client, user):
        _create_ticket(user, title="Should show")

        response = staff_authenticated_client.get(
            reverse("staff_ticket_queue") + "?status=bogus_value"
        )
        assert response.status_code == 200
        content = response.content.decode()
        assert "Should show" in content
