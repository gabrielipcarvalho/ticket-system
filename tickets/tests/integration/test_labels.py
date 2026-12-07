"""Integration tests for Labels & Tags (Phase 2) — 30 tests."""

import pytest
from django.urls import reverse

from tickets.models import Ticket, TicketLabel, TicketLabelAssignment
from tickets.repos import labels_repo


def _create_ticket(user, *, title="Label test ticket", org=None, status="new"):
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description="Test description for label tests.",
        pathway="issue",
        service_line="",
        status=status,
        urgency="medium",
        requester_id=user.id,
        organization_id=org.id if org else user.organization_id,
        opened_on_behalf=False,
    )
    return tickets_repo.create_ticket(draft, actor_id=user.id)


# ── Label CRUD Tests ────────────────────────────────────────────────


@pytest.mark.django_db
class TestLabelCRUD:
    def test_create_label(self, staff_user):
        label = labels_repo.create_label(name="Bug", colour="#ef4444", created_by_id=staff_user.id)
        assert label.name == "Bug"
        assert label.colour == "#ef4444"

    def test_create_label_invalid_colour(self, staff_user):
        with pytest.raises(Exception):
            labels_repo.create_label(name="Bad", colour="notahex", created_by_id=staff_user.id)

    def test_create_label_duplicate_name_same_org(self, staff_user, org):
        labels_repo.create_label(name="Dup", colour="#111111", organization_id=org.id, created_by_id=staff_user.id)
        with pytest.raises(Exception):
            labels_repo.create_label(name="Dup", colour="#222222", organization_id=org.id, created_by_id=staff_user.id)

    def test_create_label_same_name_different_org(self, staff_user, org, second_org):
        l1 = labels_repo.create_label(name="Shared", colour="#111111", organization_id=org.id, created_by_id=staff_user.id)
        l2 = labels_repo.create_label(name="Shared", colour="#222222", organization_id=second_org.id, created_by_id=staff_user.id)
        assert l1.id != l2.id

    def test_create_global_label_duplicate(self, staff_user):
        labels_repo.create_label(name="Global", colour="#333333", created_by_id=staff_user.id)
        with pytest.raises(Exception):
            labels_repo.create_label(name="Global", colour="#444444", created_by_id=staff_user.id)

    def test_update_label(self, staff_user):
        label = labels_repo.create_label(name="Old", colour="#111111", created_by_id=staff_user.id)
        updated = labels_repo.update_label(label.id, name="New", colour="#222222")
        assert updated.name == "New"
        assert updated.colour == "#222222"

    def test_update_label_invalid_colour(self, staff_user):
        label = labels_repo.create_label(name="Test", colour="#111111", created_by_id=staff_user.id)
        with pytest.raises(Exception):
            labels_repo.update_label(label.id, colour="bad")

    def test_delete_label(self, staff_user):
        label = labels_repo.create_label(name="Del", colour="#111111", created_by_id=staff_user.id)
        labels_repo.delete_label(label.id)
        with pytest.raises(Exception):
            labels_repo.get_label(label.id)

    def test_list_labels_all(self, staff_user):
        labels_repo.create_label(name="A", colour="#111111", created_by_id=staff_user.id)
        labels_repo.create_label(name="B", colour="#222222", created_by_id=staff_user.id)
        labels = labels_repo.list_labels()
        names = [l.name for l in labels]
        assert "A" in names
        assert "B" in names

    def test_list_labels_org_scoped(self, staff_user, org):
        labels_repo.create_label(name="Global", colour="#111111", created_by_id=staff_user.id)
        labels_repo.create_label(name="OrgOnly", colour="#222222", organization_id=org.id, created_by_id=staff_user.id)
        labels = labels_repo.list_labels(organization_id=org.id)
        names = [l.name for l in labels]
        assert "Global" in names
        assert "OrgOnly" in names


# ── Label Assignment Tests ──────────────────────────────────────────


@pytest.mark.django_db
class TestLabelAssignment:
    def test_assign_label(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        label = labels_repo.create_label(name="Tag1", colour="#111111", created_by_id=staff_user.id)
        assignment = labels_repo.assign_label(ticket_id=ticket.id, label_id=label.id, assigned_by_id=staff_user.id)
        assert assignment.label_name == "Tag1"

    def test_assign_label_duplicate(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        label = labels_repo.create_label(name="Dup", colour="#111111", created_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=ticket.id, label_id=label.id, assigned_by_id=staff_user.id)
        with pytest.raises(Exception):
            labels_repo.assign_label(ticket_id=ticket.id, label_id=label.id, assigned_by_id=staff_user.id)

    def test_remove_label(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        label = labels_repo.create_label(name="Rem", colour="#111111", created_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=ticket.id, label_id=label.id, assigned_by_id=staff_user.id)
        labels_repo.remove_label(ticket_id=ticket.id, label_id=label.id)
        ticket_labels = labels_repo.list_ticket_labels(ticket.id)
        assert len(ticket_labels) == 0

    def test_list_ticket_labels(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        l1 = labels_repo.create_label(name="A", colour="#111111", created_by_id=staff_user.id)
        l2 = labels_repo.create_label(name="B", colour="#222222", created_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=ticket.id, label_id=l1.id, assigned_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=ticket.id, label_id=l2.id, assigned_by_id=staff_user.id)
        ticket_labels = labels_repo.list_ticket_labels(ticket.id)
        assert len(ticket_labels) == 2

    def test_get_ticket_labels_map(self, staff_user, org):
        t1 = _create_ticket(staff_user, org=org, title="T1")
        t2 = _create_ticket(staff_user, org=org, title="T2")
        label = labels_repo.create_label(name="Map", colour="#111111", created_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=t1.id, label_id=label.id, assigned_by_id=staff_user.id)
        lmap = labels_repo.get_ticket_labels_map([t1.id, t2.id])
        assert str(t1.id) in lmap
        assert str(t2.id) not in lmap  # No labels on t2

    def test_list_tickets_by_label(self, staff_user, org):
        t1 = _create_ticket(staff_user, org=org, title="T1")
        t2 = _create_ticket(staff_user, org=org, title="T2")
        label = labels_repo.create_label(name="Find", colour="#111111", created_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=t1.id, label_id=label.id, assigned_by_id=staff_user.id)
        tids = labels_repo.list_tickets_by_label(label.id)
        assert t1.id in tids
        assert t2.id not in tids

    def test_delete_label_cascades_assignments(self, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        label = labels_repo.create_label(name="Cascade", colour="#111111", created_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=ticket.id, label_id=label.id, assigned_by_id=staff_user.id)
        labels_repo.delete_label(label.id)
        assert TicketLabelAssignment.objects.filter(label_id=label.id).count() == 0


# ── Label Management View Tests ─────────────────────────────────────


@pytest.mark.django_db
class TestLabelManagementView:
    def test_requires_login(self, client):
        response = client.get(reverse("label_management"))
        assert response.status_code == 302

    def test_staff_only(self, authenticated_client):
        response = authenticated_client.get(reverse("label_management"))
        assert response.status_code == 403

    def test_list_labels(self, staff_authenticated_client, staff_user):
        labels_repo.create_label(name="Vis", colour="#111111", created_by_id=staff_user.id)
        response = staff_authenticated_client.get(reverse("label_management"))
        assert response.status_code == 200
        assert "Vis" in response.content.decode()

    def test_create_label_via_post(self, staff_authenticated_client):
        response = staff_authenticated_client.post(reverse("label_management"), {
            "name": "NewLabel",
            "colour": "#abcdef",
        })
        assert response.status_code == 302
        assert TicketLabel.objects.filter(name="NewLabel").exists()

    def test_create_label_invalid_colour_via_post(self, staff_authenticated_client):
        response = staff_authenticated_client.post(reverse("label_management"), {
            "name": "BadColour",
            "colour": "notvalid",
        })
        assert response.status_code == 302
        assert not TicketLabel.objects.filter(name="BadColour").exists()


# ── Label Add/Remove View Tests ─────────────────────────────────────


@pytest.mark.django_db
class TestLabelAddRemoveViews:
    def test_add_label_requires_login(self, client, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        response = client.post(reverse("ticket_label_add", args=[ticket.reference_number]))
        assert response.status_code == 302

    def test_add_label_staff_only(self, authenticated_client, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        response = authenticated_client.post(reverse("ticket_label_add", args=[ticket.reference_number]))
        assert response.status_code == 403

    def test_add_label_success(self, staff_authenticated_client, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        label = labels_repo.create_label(name="Add", colour="#111111", created_by_id=staff_user.id)
        response = staff_authenticated_client.post(
            reverse("ticket_label_add", args=[ticket.reference_number]),
            {"label_id": str(label.id)},
        )
        assert response.status_code == 302
        assert TicketLabelAssignment.objects.filter(ticket_id=ticket.id, label_id=label.id).exists()

    def test_remove_label_success(self, staff_authenticated_client, staff_user, org):
        ticket = _create_ticket(staff_user, org=org)
        label = labels_repo.create_label(name="Rem", colour="#111111", created_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=ticket.id, label_id=label.id, assigned_by_id=staff_user.id)
        response = staff_authenticated_client.post(
            reverse("ticket_label_remove", args=[ticket.reference_number]),
            {"label_id": str(label.id)},
        )
        assert response.status_code == 302
        assert not TicketLabelAssignment.objects.filter(ticket_id=ticket.id, label_id=label.id).exists()


# ── Board Integration Tests ─────────────────────────────────────────


@pytest.mark.django_db
class TestBoardLabelIntegration:
    def test_board_has_labels_map(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        assert "labels_map" in response.context

    def test_board_has_all_labels(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        labels_repo.create_label(name="BoardLabel", colour="#111111", created_by_id=staff_user.id)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        assert "all_labels" in response.context
        names = [l.name for l in response.context["all_labels"]]
        assert "BoardLabel" in names

    def test_board_label_filter_dropdown(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        labels_repo.create_label(name="FilterDrop", colour="#111111", created_by_id=staff_user.id)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        content = response.content.decode()
        assert "FilterDrop" in content

    def test_board_label_filter_and_logic(self, staff_authenticated_client, org, staff_user):
        """AND filter: only ticket with BOTH labels returned."""
        t1 = _create_ticket(staff_user, org=org, title="Both labels")
        t2 = _create_ticket(staff_user, org=org, title="One label only")
        l1 = labels_repo.create_label(name="AND-A", colour="#111111", created_by_id=staff_user.id)
        l2 = labels_repo.create_label(name="AND-B", colour="#222222", created_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=t1.id, label_id=l1.id, assigned_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=t1.id, label_id=l2.id, assigned_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=t2.id, label_id=l1.id, assigned_by_id=staff_user.id)
        response = staff_authenticated_client.get(
            reverse("kanban_board") + f"?label={l1.id}&label={l2.id}"
        )
        board = response.context["board_data"]
        assert board.total_tickets == 1

    def test_board_label_filter(self, staff_authenticated_client, org, staff_user):
        t1 = _create_ticket(staff_user, org=org, title="Tagged")
        t2 = _create_ticket(staff_user, org=org, title="Untagged")
        label = labels_repo.create_label(name="Filter", colour="#111111", created_by_id=staff_user.id)
        labels_repo.assign_label(ticket_id=t1.id, label_id=label.id, assigned_by_id=staff_user.id)
        response = staff_authenticated_client.get(reverse("kanban_board") + f"?label={label.id}")
        board = response.context["board_data"]
        assert board.total_tickets == 1


@pytest.mark.django_db
class TestLabelUpdateDeleteViews:
    """Tests for label update and delete view endpoints."""

    def test_update_requires_login(self, client, staff_user):
        label = labels_repo.create_label(name="Up", colour="#111111", created_by_id=staff_user.id)
        response = client.post(reverse("label_update", kwargs={"label_id": label.id}))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_update_staff_only(self, authenticated_client, staff_user):
        label = labels_repo.create_label(name="Up2", colour="#111111", created_by_id=staff_user.id)
        response = authenticated_client.post(reverse("label_update", kwargs={"label_id": label.id}))
        assert response.status_code == 403

    def test_update_label_via_post(self, staff_authenticated_client, staff_user):
        label = labels_repo.create_label(name="OldName", colour="#111111", created_by_id=staff_user.id)
        response = staff_authenticated_client.post(
            reverse("label_update", kwargs={"label_id": label.id}),
            {"name": "NewName", "colour": "#222222"},
        )
        assert response.status_code == 302
        updated = labels_repo.get_label(label.id)
        assert updated.name == "NewName"
        assert updated.colour == "#222222"

    def test_update_preserves_description_when_absent(self, staff_authenticated_client, staff_user):
        label = labels_repo.create_label(name="Desc", colour="#111111", description="Keep me", created_by_id=staff_user.id)
        response = staff_authenticated_client.post(
            reverse("label_update", kwargs={"label_id": label.id}),
            {"name": "Desc", "colour": "#111111"},
        )
        assert response.status_code == 302
        updated = labels_repo.get_label(label.id)
        assert updated.description == "Keep me"

    def test_delete_requires_login(self, client, staff_user):
        label = labels_repo.create_label(name="Del", colour="#111111", created_by_id=staff_user.id)
        response = client.post(reverse("label_delete", kwargs={"label_id": label.id}))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_delete_staff_only(self, authenticated_client, staff_user):
        label = labels_repo.create_label(name="Del2", colour="#111111", created_by_id=staff_user.id)
        response = authenticated_client.post(reverse("label_delete", kwargs={"label_id": label.id}))
        assert response.status_code == 403

    def test_delete_label_via_post(self, staff_authenticated_client, staff_user):
        label = labels_repo.create_label(name="Del3", colour="#111111", created_by_id=staff_user.id)
        response = staff_authenticated_client.post(reverse("label_delete", kwargs={"label_id": label.id}))
        assert response.status_code == 302
        assert not TicketLabel.objects.filter(id=label.id).exists()
