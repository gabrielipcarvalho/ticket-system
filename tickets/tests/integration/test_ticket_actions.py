"""Integration tests for ticket lifecycle actions: transition, assign, classify."""

import pytest
from django.urls import reverse

from accounts.models import User
from tickets.models import Ticket as TicketModel,  EventLog, Ticket


def _create_ticket(user, *, title="Test ticket", org=None):
    """Helper: create a ticket via the repo for test setup."""
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description="Test ticket for action testing.",
        pathway="issue",
        service_line="",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=org.id if org else user.organization_id,
        opened_on_behalf=False,
    )
    return tickets_repo.create_ticket(draft, actor_id=user.id)


# ─────────────────────────────────────────────────────────────────────
# Transition Tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestTransitionView:
    def test_requires_login(self, client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"action": "triage"})
        assert response.status_code == 302
        assert "/accounts/login/" in response.url

    def test_end_user_forbidden(self, authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = authenticated_client.post(url, {"action": "triage"})
        assert response.status_code == 403

    def test_triage_sets_status_and_timestamp(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        # Phase 0: triage requires classification
        TicketModel.objects.filter(pk=ticket.id).update(category="product_bug", subcategory="ui_frontend")
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(url, {"action": "triage"})
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.status == "triaged"
        assert updated.triaged_at is not None

    def test_start_sets_status_and_timestamp(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        staff_u = User.objects.filter(role__in=["staff", "admin"]).first()
        TicketModel.objects.filter(pk=ticket.id).update(status="triaged", category="product_bug", assignee=staff_u)
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(url, {"action": "start"})
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.status == "in_progress"
        assert updated.started_at is not None

    def test_resolve_sets_status_and_timestamp(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        Ticket.objects.filter(pk=ticket.id).update(status="in_progress")
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(url, {"action": "resolve"})
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.status == "resolved"
        assert updated.resolved_at is not None

    def test_reopen_from_resolved_clears_timestamps(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        from django.utils import timezone
        now = timezone.now()
        Ticket.objects.filter(pk=ticket.id).update(
            status="resolved", resolved_at=now,
        )
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(url, {"action": "reopen"})
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.status == "in_progress"
        assert updated.resolved_at is None
        
    def test_back_to_triage(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        Ticket.objects.filter(pk=ticket.id).update(status="in_progress")
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(url, {"action": "back_to_triage"})
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.status == "triaged"

    def test_invalid_transition_shows_error(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        # NEW -> resolve is invalid
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(url, {"action": "resolve"}, follow=True)
        content = response.content.decode()
        assert "Cannot resolve" in content

    def test_missing_action_shows_error(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(url, {}, follow=True)
        content = response.content.decode()
        assert "No action specified" in content

    def test_nonexistent_ticket_404(self, staff_authenticated_client):
        url = reverse("ticket_transition", kwargs={"ref": 99999})
        response = staff_authenticated_client.post(url, {"action": "triage"})
        assert response.status_code == 404

    def test_creates_event_log(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        TicketModel.objects.filter(pk=ticket.id).update(category="product_bug", subcategory="ui_frontend")
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        staff_authenticated_client.post(url, {"action": "triage"})
        events = EventLog.objects.filter(ticket_id=ticket.id, action="transitioned")
        assert events.count() == 1
        event = events.first()
        assert event.old_value == "new"
        assert event.new_value == "triaged"

    def test_client_manager_can_transition(self, client, client_manager_user, user):
        ticket = _create_ticket(user)
        TicketModel.objects.filter(pk=ticket.id).update(category="product_bug", subcategory="ui_frontend")
        client.force_login(client_manager_user)
        url = reverse("ticket_transition", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"action": "triage"})
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.status == "triaged"


# ─────────────────────────────────────────────────────────────────────
# Assign Tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestAssignView:
    def test_requires_login(self, client, user, staff_user):
        ticket = _create_ticket(user)
        TicketModel.objects.filter(pk=ticket.id).update(status="triaged", category="product_bug")
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"assignee_id": str(staff_user.id)})
        assert response.status_code == 302
        assert "/accounts/login/" in response.url

    def test_end_user_forbidden(self, authenticated_client, user, staff_user):
        ticket = _create_ticket(user)
        TicketModel.objects.filter(pk=ticket.id).update(status="triaged", category="product_bug")
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        response = authenticated_client.post(url, {"assignee_id": str(staff_user.id)})
        assert response.status_code == 403

    def test_assign_to_staff_user(self, staff_authenticated_client, user, staff_user):
        ticket = _create_ticket(user)
        TicketModel.objects.filter(pk=ticket.id).update(status="triaged", category="product_bug")
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(url, {"assignee_id": str(staff_user.id)})
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.assignee_id == staff_user.id

    def test_unassign(self, staff_authenticated_client, user, staff_user):
        ticket = _create_ticket(user)
        TicketModel.objects.filter(pk=ticket.id).update(status="triaged", category="product_bug")
        Ticket.objects.filter(pk=ticket.id).update(assignee=staff_user)
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(url, {"assignee_id": ""})
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.assignee_id is None

    def test_invalid_uuid_shows_error(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        TicketModel.objects.filter(pk=ticket.id).update(status="triaged", category="product_bug")
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(
            url, {"assignee_id": "not-a-uuid"}, follow=True
        )
        content = response.content.decode()
        assert "Invalid assignee" in content

    def test_non_staff_assignee_rejected(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        TicketModel.objects.filter(pk=ticket.id).update(status="triaged", category="product_bug")
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        # user is an end_user, not staff — should be rejected
        response = staff_authenticated_client.post(
            url, {"assignee_id": str(user.id)}, follow=True
        )
        content = response.content.decode()
        assert "not a staff member" in content

    def test_creates_event_log(self, staff_authenticated_client, user, staff_user):
        ticket = _create_ticket(user)
        TicketModel.objects.filter(pk=ticket.id).update(status="triaged", category="product_bug")
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        staff_authenticated_client.post(url, {"assignee_id": str(staff_user.id)})
        events = EventLog.objects.filter(ticket_id=ticket.id, action="assigned")
        assert events.count() == 1

    def test_nonexistent_ticket_404(self, staff_authenticated_client, staff_user):
        url = reverse("ticket_assign", kwargs={"ref": 99999})
        response = staff_authenticated_client.post(
            url, {"assignee_id": str(staff_user.id)}
        )
        assert response.status_code == 404


# ─────────────────────────────────────────────────────────────────────
# Classify Tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestClassifyView:
    def test_requires_login(self, client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_classify", kwargs={"ref": ticket.reference_number})
        response = client.post(url, {"category": "product_bug", "subcategory": "ui_frontend"})
        assert response.status_code == 302
        assert "/accounts/login/" in response.url

    def test_end_user_forbidden(self, authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_classify", kwargs={"ref": ticket.reference_number})
        response = authenticated_client.post(
            url, {"category": "product_bug", "subcategory": "ui_frontend"}
        )
        assert response.status_code == 403

    def test_valid_classification(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_classify", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(
            url, {"category": "product_bug", "subcategory": "ui_frontend"}
        )
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.category == "product_bug"
        assert updated.subcategory == "ui_frontend"
        assert updated.urgency != ""  # urgency should be computed

    def test_invalid_category_shows_error(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_classify", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(
            url, {"category": "nonexistent", "subcategory": "also_bad"}, follow=True
        )
        content = response.content.decode()
        assert "Classification failed" in content

    def test_missing_fields_shows_error(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_classify", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(
            url, {"category": "product_bug", "subcategory": ""}, follow=True
        )
        content = response.content.decode()
        assert "Category and subcategory are required" in content

    def test_creates_event_log(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_classify", kwargs={"ref": ticket.reference_number})
        staff_authenticated_client.post(
            url, {"category": "product_bug", "subcategory": "ui_frontend"}
        )
        events = EventLog.objects.filter(ticket_id=ticket.id, action="classified")
        assert events.count() == 1

    def test_urgency_computed_by_service(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_classify", kwargs={"ref": ticket.reference_number})
        staff_authenticated_client.post(
            url, {"category": "product_bug", "subcategory": "ui_frontend"}
        )
        updated = Ticket.objects.get(pk=ticket.id)
        # product_bug / ui_frontend urgency_range is (medium, high), floor=medium
        assert updated.urgency == "medium"

    def test_nonexistent_ticket_404(self, staff_authenticated_client):
        url = reverse("ticket_classify", kwargs={"ref": 99999})
        response = staff_authenticated_client.post(
            url, {"category": "product_bug", "subcategory": "ui_frontend"}
        )
        assert response.status_code == 404

    def test_classify_with_subcategory_detail(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_classify", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(url, {
            "category": "product_bug",
            "subcategory": "other",
            "subcategory_detail": "Custom bug description",
        })
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.subcategory == "other"
        assert updated.subcategory_detail == "Custom bug description"

    def test_classify_non_other_clears_subcategory_detail(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        # First set subcategory_detail
        Ticket.objects.filter(pk=ticket.id).update(
            subcategory="other", subcategory_detail="Old detail",
        )
        url = reverse("ticket_classify", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.post(url, {
            "category": "product_bug",
            "subcategory": "ui_frontend",
            "subcategory_detail": "Should be cleared",
        })
        assert response.status_code == 302
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.subcategory == "ui_frontend"
        assert updated.subcategory_detail == ""


# ─────────────────────────────────────────────────────────────────────
# Detail Action Context Tests
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestDetailActionContext:
    def test_staff_sees_action_bar(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.get(url)
        content = response.content.decode()
        assert "Staff actions" in content

    def test_end_user_no_action_bar(self, authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = authenticated_client.get(url)
        content = response.content.decode()
        assert "Staff actions" not in content

    def test_new_ticket_shows_triage_button(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.get(url)
        content = response.content.decode()
        assert "Triage" in content

    def test_staff_sees_assignee_dropdown(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        TicketModel.objects.filter(pk=ticket.id).update(status="triaged", category="product_bug")
        url = reverse("ticket_detail", kwargs={"ref": ticket.reference_number})
        response = staff_authenticated_client.get(url)
        content = response.content.decode()
        assert "assignee-select" in content


@pytest.mark.django_db
class TestLifecyclePreconditions:
    """Integration tests for Phase 0 lifecycle preconditions."""

    def test_assign_blocked_on_new_ticket(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        assert ticket.status == "new"
        url = reverse("ticket_assign", kwargs={"ref": ticket.reference_number})
        staff_users = User.objects.filter(role__in=["staff", "admin"])
        if staff_users.exists():
            response = staff_authenticated_client.post(url, {"assignee_id": str(staff_users.first().id)})
            assert response.status_code == 302
            # Ticket should still be new, no assignee
            updated = Ticket.objects.get(pk=ticket.id)
            assert updated.status == "new"

    def test_classify_auto_transitions_new_to_triaged(self, staff_authenticated_client, user):
        ticket = _create_ticket(user)
        assert ticket.status == "new"
        url = reverse("ticket_classify", kwargs={"ref": ticket.reference_number})
        staff_authenticated_client.post(url, {"category": "product_bug", "subcategory": "ui_frontend"})
        updated = Ticket.objects.get(pk=ticket.id)
        assert updated.status == "triaged"
        assert updated.triaged_at is not None

