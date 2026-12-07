import pytest
from django.urls import reverse

from tickets.models import Ticket, TicketParticipant
from tickets.repos import participants_repo
from tickets.tests.integration.test_views import INTAKE_V2_DEFAULTS


def _create_ticket(user, *, title="Permission test ticket", org=None):
    """Helper to create a ticket via the repo for test setup."""
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description="Description for permission testing purposes.",
        pathway="issue",
        service_line="",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=org.id if org else user.organization_id,
        opened_on_behalf=False,
    )
    return tickets_repo.create_ticket(draft, actor_id=user.id)


def _create_on_behalf_ticket(staff_user, org, *, title="On-behalf ticket"):
    """Helper to create an on-behalf-of ticket."""
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description="Created by staff on behalf of organization.",
        pathway="issue",
        service_line="",
        status="new",
        urgency="medium",
        requester_id=staff_user.id,
        organization_id=org.id,
        opened_on_behalf=True,
    )
    return tickets_repo.create_ticket(draft, actor_id=staff_user.id)


@pytest.mark.django_db
class TestEndUserTicketListVisibility:
    def test_end_user_sees_own_tickets(self, authenticated_client, user):
        ticket = _create_ticket(user)
        response = authenticated_client.get(reverse("ticket_list"))
        assert response.status_code == 200
        content = response.content.decode()
        assert f"TK-{ticket.reference_number:08d}" in content

    def test_end_user_does_not_see_other_users_tickets(
        self, authenticated_client, user, second_org_user
    ):
        _create_ticket(user, title="My ticket")
        _create_ticket(second_org_user, title="Not my ticket")
        response = authenticated_client.get(reverse("ticket_list"))
        content = response.content.decode()
        assert "My ticket" in content
        assert "Not my ticket" not in content

    def test_end_user_sees_participant_tickets(
        self, authenticated_client, user, second_org_user
    ):
        other_ticket = _create_ticket(second_org_user, title="Shared ticket")
        TicketParticipant.objects.create(
            ticket_id=other_ticket.id,
            email=user.email,
            role="cc",
            is_active=True,
        )
        response = authenticated_client.get(reverse("ticket_list"))
        content = response.content.decode()
        assert "Shared ticket" in content

    def test_participant_inactive_not_shown(
        self, authenticated_client, user, second_org_user
    ):
        other_ticket = _create_ticket(second_org_user, title="Inactive CC ticket")
        TicketParticipant.objects.create(
            ticket_id=other_ticket.id,
            email=user.email,
            role="cc",
            is_active=False,
        )
        response = authenticated_client.get(reverse("ticket_list"))
        content = response.content.decode()
        assert "Inactive CC ticket" not in content

    def test_org_admin_sees_all_org_tickets(
        self, org_admin_authenticated_client, org_admin_user, user
    ):
        _create_ticket(user, title="Colleague ticket")
        response = org_admin_authenticated_client.get(reverse("ticket_list"))
        content = response.content.decode()
        assert "Colleague ticket" in content

    def test_org_admin_does_not_see_other_org_tickets(
        self, org_admin_authenticated_client, second_org_user
    ):
        _create_ticket(second_org_user, title="Other org ticket")
        response = org_admin_authenticated_client.get(reverse("ticket_list"))
        content = response.content.decode()
        assert "Other org ticket" not in content


@pytest.mark.django_db
class TestTicketDetailPermissions:
    def test_participant_can_view_detail(self, client, user, second_org_user):
        ticket = _create_ticket(second_org_user, title="Participant detail ticket")
        TicketParticipant.objects.create(
            ticket_id=ticket.id,
            email=user.email,
            role="cc",
            is_active=True,
        )
        client.force_login(user)
        response = client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        assert response.status_code == 200

    def test_non_participant_gets_404(self, client, user, second_org_user):
        ticket = _create_ticket(second_org_user, title="Forbidden ticket")
        client.force_login(user)
        response = client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        assert response.status_code == 404

    def test_org_admin_can_view_org_ticket(
        self, org_admin_authenticated_client, user
    ):
        ticket = _create_ticket(user, title="Org admin viewable ticket")
        response = org_admin_authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        assert response.status_code == 200

    def test_org_admin_cannot_view_other_org_ticket(
        self, org_admin_authenticated_client, second_org_user
    ):
        ticket = _create_ticket(second_org_user, title="Other org detail")
        response = org_admin_authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        assert response.status_code == 404

    def test_participant_sees_no_action_bar(self, client, user, second_org_user):
        ticket = _create_ticket(second_org_user)
        TicketParticipant.objects.create(
            ticket_id=ticket.id,
            email=user.email,
            role="cc",
            is_active=True,
        )
        client.force_login(user)
        response = client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        content = response.content.decode()
        assert "Staff actions" not in content

    def test_org_admin_sees_no_action_bar(
        self, org_admin_authenticated_client, user
    ):
        ticket = _create_ticket(user)
        response = org_admin_authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        content = response.content.decode()
        assert "Staff actions" not in content


@pytest.mark.django_db
class TestOnBehalfOfCreation:
    def test_staff_sees_org_dropdown_on_get(self, staff_authenticated_client, acme_org):
        # The dropdown lists orgs other than the staff member's own, so one must exist.
        response = staff_authenticated_client.get(
            reverse("ticket_intake", args=["issue"])
        )
        assert response.status_code == 200
        content = response.content.decode()
        assert "on_behalf_org_id" in content
        assert "Open on behalf of" in content

    def test_end_user_no_org_dropdown(self, authenticated_client):
        response = authenticated_client.get(
            reverse("ticket_intake", args=["issue"])
        )
        assert response.status_code == 200
        content = response.content.decode()
        assert "on_behalf_org_id" not in content

    def test_staff_creates_on_behalf_ticket(
        self, staff_authenticated_client, staff_user, second_org
    ):
        response = staff_authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {
                "title": "On-behalf issue for client",
                "description": "Staff is creating this ticket on behalf of a client organization.",
                "service_line": "",
                **INTAKE_V2_DEFAULTS,
                "on_behalf_org_id": str(second_org.id),
            },
        )
        assert response.status_code == 302
        ticket = Ticket.objects.get(title="On-behalf issue for client")
        assert ticket.requester_id == staff_user.id
        assert ticket.organization_id == second_org.id
        assert ticket.opened_on_behalf is True

    def test_staff_creates_own_ticket_without_on_behalf(
        self, staff_authenticated_client, staff_user
    ):
        response = staff_authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {
                "title": "Staff own ticket",
                "description": "Staff creating a ticket for themselves, no on-behalf.",
                "service_line": "",
                **INTAKE_V2_DEFAULTS,
            },
        )
        assert response.status_code == 302
        ticket = Ticket.objects.get(title="Staff own ticket")
        assert ticket.requester_id == staff_user.id
        assert ticket.organization_id == staff_user.organization_id
        assert ticket.opened_on_behalf is False

    def test_on_behalf_invalid_org_rejected(self, staff_authenticated_client):
        response = staff_authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {
                "title": "Invalid org ticket",
                "description": "This should fail because the org UUID is invalid.",
                "service_line": "",
                **INTAKE_V2_DEFAULTS,
                "on_behalf_org_id": "00000000-0000-0000-0000-000000000000",
            },
        )
        assert response.status_code == 200
        content = response.content.decode()
        assert "Invalid organization selected" in content

    def test_end_user_on_behalf_ignored(
        self, authenticated_client, user, second_org
    ):
        response = authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {
                "title": "End user trying on-behalf",
                "description": "End users cannot create on-behalf tickets, so this should be ignored.",
                "service_line": "",
                **INTAKE_V2_DEFAULTS,
                "on_behalf_org_id": str(second_org.id),
            },
        )
        assert response.status_code == 302
        ticket = Ticket.objects.get(title="End user trying on-behalf")
        assert ticket.requester_id == user.id
        assert ticket.organization_id == user.organization_id
        assert ticket.opened_on_behalf is False


@pytest.mark.django_db
class TestOnBehalfOfBanner:
    def test_banner_shows_staff_and_org_name(
        self, staff_authenticated_client, staff_user, org
    ):
        ticket = _create_on_behalf_ticket(staff_user, org, title="Banner test ticket")
        response = staff_authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        content = response.content.decode()
        assert "on behalf of" in content
        assert staff_user.get_full_name() in content
        assert org.name in content

    def test_no_banner_for_normal_ticket(self, authenticated_client, user):
        ticket = _create_ticket(user, title="Normal ticket no banner")
        response = authenticated_client.get(
            reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        )
        content = response.content.decode()
        assert "on behalf of" not in content


@pytest.mark.django_db
class TestStaffRedirect:
    def test_staff_redirected_from_ticket_list_to_queue(
        self, staff_authenticated_client
    ):
        response = staff_authenticated_client.get(reverse("ticket_list"))
        assert response.status_code == 302
        assert reverse("staff_ticket_queue") in response.url


@pytest.mark.django_db
class TestParticipantRepo:
    def test_is_participant_true(self, user, second_org_user):
        ticket = _create_ticket(second_org_user)
        TicketParticipant.objects.create(
            ticket_id=ticket.id,
            email=user.email,
            role="cc",
            is_active=True,
        )
        assert participants_repo.is_participant(
            ticket_id=ticket.id, user_email=user.email
        )

    def test_is_participant_false(self, user, second_org_user):
        ticket = _create_ticket(second_org_user)
        assert not participants_repo.is_participant(
            ticket_id=ticket.id, user_email=user.email
        )
