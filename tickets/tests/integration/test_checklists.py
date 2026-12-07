"""Integration tests for Checklists (Phase 4) — 25 tests."""

import pytest
from django.urls import reverse

from tickets.models import ChecklistItem, Ticket, TicketChecklist
from tickets.repos import checklists_repo


def _create_ticket(user, *, title="Checklist test", org=None, status="new"):
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description="Test description for checklist tests.",
        pathway="issue",
        service_line="",
        status=status,
        urgency="medium",
        requester_id=user.id,
        organization_id=org.id if org else user.organization_id,
        opened_on_behalf=False,
    )
    return tickets_repo.create_ticket(draft, actor_id=user.id)


# ── Repo Tests ──────────────────────────────────────────────────────


@pytest.mark.django_db
class TestChecklistRepo:
    def test_create_checklist(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=ticket.id, title="Tasks", created_by_id=staff_user.id)
        assert cl.title == "Tasks"
        assert cl.ticket_id == ticket.id

    def test_update_checklist(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=ticket.id, title="Old", created_by_id=staff_user.id)
        updated = checklists_repo.update_checklist(cl.id, title="New")
        assert updated.title == "New"

    def test_delete_checklist(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=ticket.id, title="Del", created_by_id=staff_user.id)
        checklists_repo.delete_checklist(cl.id)
        assert TicketChecklist.objects.filter(id=cl.id).count() == 0

    def test_list_checklists(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        checklists_repo.create_checklist(ticket_id=ticket.id, title="A", created_by_id=staff_user.id)
        checklists_repo.create_checklist(ticket_id=ticket.id, title="B", created_by_id=staff_user.id)
        cls = checklists_repo.list_checklists(ticket.id)
        assert len(cls) == 2

    def test_create_item(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=ticket.id, created_by_id=staff_user.id)
        item = checklists_repo.create_item(checklist_id=cl.id, text="Do thing")
        assert item.text == "Do thing"
        assert not item.is_completed

    def test_toggle_item(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=ticket.id, created_by_id=staff_user.id)
        item = checklists_repo.create_item(checklist_id=cl.id, text="Toggle me")
        toggled = checklists_repo.toggle_item(item.id, completed_by_id=staff_user.id)
        assert toggled.is_completed
        assert toggled.completed_by_id == staff_user.id
        untoggled = checklists_repo.toggle_item(item.id)
        assert not untoggled.is_completed

    def test_delete_item(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=ticket.id, created_by_id=staff_user.id)
        item = checklists_repo.create_item(checklist_id=cl.id, text="Del")
        checklists_repo.delete_item(item.id)
        assert ChecklistItem.objects.filter(id=item.id).count() == 0

    def test_get_checklist_progress(self, staff_user, org):
        t1 = _create_ticket(staff_user, org=org, title="T1")
        cl = checklists_repo.create_checklist(ticket_id=t1.id, created_by_id=staff_user.id)
        checklists_repo.create_item(checklist_id=cl.id, text="A")
        i2 = checklists_repo.create_item(checklist_id=cl.id, text="B")
        checklists_repo.toggle_item(i2.id)
        progress = checklists_repo.get_checklist_progress([t1.id])
        assert str(t1.id) in progress
        done, total = progress[str(t1.id)]
        assert done == 1
        assert total == 2

    def test_progress_empty_ticket(self, staff_user, org):
        t1 = _create_ticket(staff_user, org=org)
        progress = checklists_repo.get_checklist_progress([t1.id])
        assert str(t1.id) not in progress

    def test_delete_checklist_cascades_items(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=ticket.id, created_by_id=staff_user.id)
        checklists_repo.create_item(checklist_id=cl.id, text="Item")
        checklists_repo.delete_checklist(cl.id)
        assert ChecklistItem.objects.filter(checklist_id=cl.id).count() == 0

    def test_items_ordered_by_position(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=ticket.id, created_by_id=staff_user.id)
        checklists_repo.create_item(checklist_id=cl.id, text="First")
        checklists_repo.create_item(checklist_id=cl.id, text="Second")
        cls = checklists_repo.list_checklists(ticket.id)
        assert cls[0].items[0].text == "First"
        assert cls[0].items[1].text == "Second"


# ── View Tests ──────────────────────────────────────────────────────


@pytest.mark.django_db
class TestChecklistViews:
    def test_add_checklist_requires_login(self, client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        response = client.post(reverse("checklist_add", args=[t.reference_number]))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_add_checklist_staff_only(self, authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        response = authenticated_client.post(reverse("checklist_add", args=[t.reference_number]))
        assert response.status_code == 403

    def test_add_checklist_success(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.post(
            reverse("checklist_add", args=[t.reference_number]),
            {"title": "My Tasks"},
        )
        assert response.status_code == 302
        assert TicketChecklist.objects.filter(ticket_id=t.id).count() == 1

    def test_edit_checklist_success(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=t.id, title="Old", created_by_id=staff_user.id)
        response = staff_authenticated_client.post(
            reverse("checklist_edit", kwargs={"ref": t.reference_number, "checklist_id": cl.id}),
            {"title": "New"},
        )
        assert response.status_code == 302
        cl_obj = TicketChecklist.objects.get(id=cl.id)
        assert cl_obj.title == "New"

    def test_delete_checklist_success(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=t.id, created_by_id=staff_user.id)
        response = staff_authenticated_client.post(
            reverse("checklist_delete", kwargs={"ref": t.reference_number, "checklist_id": cl.id}),
        )
        assert response.status_code == 302
        assert not TicketChecklist.objects.filter(id=cl.id).exists()

    def test_add_item_success(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=t.id, created_by_id=staff_user.id)
        response = staff_authenticated_client.post(
            reverse("checklist_item_add", kwargs={"ref": t.reference_number, "checklist_id": cl.id}),
            {"text": "Do something"},
        )
        assert response.status_code == 302
        assert ChecklistItem.objects.filter(checklist_id=cl.id).count() == 1

    def test_toggle_item_success(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=t.id, created_by_id=staff_user.id)
        item = checklists_repo.create_item(checklist_id=cl.id, text="Toggle")
        response = staff_authenticated_client.post(
            reverse("checklist_item_toggle", kwargs={
                "ref": t.reference_number,
                "checklist_id": cl.id,
                "item_id": item.id,
            }),
        )
        assert response.status_code == 302
        item_obj = ChecklistItem.objects.get(id=item.id)
        assert item_obj.is_completed

    def test_toggle_item_not_found(self, staff_authenticated_client, staff_user, org):
        from uuid import uuid4
        t = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=t.id, created_by_id=staff_user.id)
        response = staff_authenticated_client.post(
            reverse("checklist_item_toggle", kwargs={
                "ref": t.reference_number,
                "checklist_id": cl.id,
                "item_id": uuid4(),
            }),
        )
        assert response.status_code == 404


# ── Board Integration ───────────────────────────────────────────────


@pytest.mark.django_db
class TestBoardChecklistIntegration:
    def test_board_has_checklist_progress_map(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        assert "checklist_progress_map" in response.context

    def test_add_item_requires_login(self, client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=t.id, created_by_id=staff_user.id)
        response = client.post(reverse("checklist_item_add", kwargs={"ref": t.reference_number, "checklist_id": cl.id}))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_add_item_staff_only(self, authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=t.id, created_by_id=staff_user.id)
        response = authenticated_client.post(reverse("checklist_item_add", kwargs={"ref": t.reference_number, "checklist_id": cl.id}))
        assert response.status_code == 403

    def test_add_item_empty_text(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=t.id, created_by_id=staff_user.id)
        response = staff_authenticated_client.post(
            reverse("checklist_item_add", kwargs={"ref": t.reference_number, "checklist_id": cl.id}),
            {"text": ""},
        )
        assert response.status_code == 302
        assert ChecklistItem.objects.filter(checklist_id=cl.id).count() == 0

    def test_progress_complete(self, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=t.id, created_by_id=staff_user.id)
        i1 = checklists_repo.create_item(checklist_id=cl.id, text="A")
        i2 = checklists_repo.create_item(checklist_id=cl.id, text="B")
        checklists_repo.toggle_item(i1.id)
        checklists_repo.toggle_item(i2.id)
        progress = checklists_repo.get_checklist_progress([t.id])
        done, total = progress[str(t.id)]
        assert done == 2
        assert total == 2

    def test_progress_map_has_data(self, staff_authenticated_client, org, staff_user):
        t = _create_ticket(staff_user, org=org)
        cl = checklists_repo.create_checklist(ticket_id=t.id, created_by_id=staff_user.id)
        checklists_repo.create_item(checklist_id=cl.id, text="A")
        response = staff_authenticated_client.get(reverse("kanban_board"))
        progress = response.context["checklist_progress_map"]
        assert str(t.id) in progress
