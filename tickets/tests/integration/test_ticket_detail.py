import pytest
from django.urls import reverse

from tickets.models import Ticket


def _create_ticket(user, *, title="Detail test ticket", org=None):
    """Helper to create a ticket via the repo for test setup."""
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description="Detailed description for testing the detail view.",
        pathway="issue",
        service_line="",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=org.id if org else user.organization_id,
        opened_on_behalf=False,
    )
    return tickets_repo.create_ticket(draft, actor_id=user.id)


@pytest.mark.django_db
class TestTicketDetailAccess:
    def test_requires_login(self, client, user):
        ticket = _create_ticket(user)
        response = client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        assert response.status_code == 302
        assert "/accounts/login/" in response.url

    def test_nonexistent_ref_404(self, authenticated_client):
        response = authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": 99999})
        )
        assert response.status_code == 404

    def test_owner_can_view(self, authenticated_client, user):
        ticket = _create_ticket(user)
        response = authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        assert response.status_code == 200

    def test_non_owner_gets_404(self, client, user, unlinked_user):
        ticket = _create_ticket(user)
        client.force_login(unlinked_user)
        response = client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        assert response.status_code == 404

    def test_staff_can_view_any(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        response = staff_authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        assert response.status_code == 200

    def test_client_manager_can_view_any(self, client, client_manager_user, user):
        ticket = _create_ticket(user)
        client.force_login(client_manager_user)
        response = client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        assert response.status_code == 200


@pytest.mark.django_db
class TestTicketDetailContent:
    def test_shows_ref_and_title(self, authenticated_client, user):
        ticket = _create_ticket(user, title="My special ticket")
        response = authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        content = response.content.decode()
        assert f"TK-{ticket.reference_number:08d}" in content
        assert "My special ticket" in content

    def test_shows_description(self, authenticated_client, user):
        ticket = _create_ticket(user)
        response = authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        content = response.content.decode()
        assert "Detailed description for testing" in content

    def test_shows_status_and_urgency(self, authenticated_client, user):
        ticket = _create_ticket(user)
        response = authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        content = response.content.decode()
        assert "New" in content
        assert "Medium" in content

    def test_shows_timeline(self, authenticated_client, user):
        ticket = _create_ticket(user)
        response = authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        content = response.content.decode()
        assert "Activity timeline" in content  # aria-label on timeline section
        assert "Created" in content  # EventLog "created" action in timeline

    def test_handles_null_optional_fields(self, authenticated_client, user):
        ticket = _create_ticket(user)
        response = authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        content = response.content.decode()
        assert response.status_code == 200
        assert "Unassigned" in content
        assert "Uncategorized" in content


@pytest.mark.django_db
class TestTicketListClickable:
    def test_rows_link_to_detail(self, authenticated_client, user):
        ticket = _create_ticket(user, title="Clickable ticket")
        response = authenticated_client.get(reverse("ticket_list"))
        content = response.content.decode()
        detail_url = reverse(
            "ticket_detail", kwargs={"ref": ticket.reference_number}
        )
        assert detail_url in content


@pytest.mark.django_db
class TestModelFields:
    def test_user_is_org_admin_default_false(self, user):
        assert user.is_org_admin is False

    def test_ticket_timestamp_fields_nullable(self, user):
        ticket_dto = _create_ticket(user)
        ticket = Ticket.objects.get(pk=ticket_dto.id)
        assert ticket.triaged_at is None
        assert ticket.started_at is None


@pytest.mark.django_db
class TestReporterContextPanel:
    """Phase 6 — Reporter's context panel rendering."""

    def _create_ticket_with_fields(self, user, **field_overrides):
        from tickets.repos import tickets_repo
        from tickets.types.dto import TicketDraft

        defaults = {
            "title": "Detail test",
            "description": "Description for detail test - long enough.",
            "pathway": "issue",
            "service_line": "",
            "status": "new",
            "urgency": "medium",
            "requester_id": user.id,
            "organization_id": user.organization_id,
            "opened_on_behalf": False,
            "affected_person": "",
            "desired_outcome": "",
            "already_tried": "",
            "impact_scope": "",
            "source_url": "",
        }
        defaults.update(field_overrides)
        return tickets_repo.create_ticket(TicketDraft(**defaults), actor_id=user.id)

    def test_detail_renders_all_new_fields(self, authenticated_client, user):
        ticket = self._create_ticket_with_fields(
            user,
            title="Renders all fields",
            affected_person="Alice Example",
            desired_outcome="Restore mailbox access",
            already_tried="Checked spam folder",
            impact_scope="several",
            source_url="https://portal.example/mail",
        )
        response = authenticated_client.get(reverse("ticket_detail", args=[ticket.reference_number]))
        assert response.status_code == 200
        html = response.content.decode()
        assert "Reporter's context" in html
        assert "Alice Example" in html
        assert "Restore mailbox access" in html
        assert "Checked spam folder" in html
        assert "Several people" in html
        assert "https://portal.example/mail" in html

    def test_detail_hides_panel_for_legacy_ticket(self, authenticated_client, user):
        ticket = self._create_ticket_with_fields(user, title="Legacy ticket body")
        response = authenticated_client.get(reverse("ticket_detail", args=[ticket.reference_number]))
        assert response.status_code == 200
        html = response.content.decode()
        assert "Reporter's context" not in html

    def test_detail_renders_partial_new_fields(self, authenticated_client, user):
        ticket = self._create_ticket_with_fields(
            user,
            title="Partial fields",
            affected_person="Only this one",
            impact_scope="one",
        )
        response = authenticated_client.get(reverse("ticket_detail", args=[ticket.reference_number]))
        html = response.content.decode()
        assert response.status_code == 200
        assert "Reporter's context" in html
        assert "Only this one" in html
        assert "One person" in html
        assert '<dt class="text-xs text-gray-500 mb-0.5">Desired outcome</dt>' not in html
        assert '<dt class="text-xs text-gray-500 mb-0.5">Already tried</dt>' not in html
        assert '<dt class="text-xs text-gray-500 mb-0.5">URL</dt>' not in html
