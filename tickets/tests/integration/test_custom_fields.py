"""Integration tests for Custom Fields (Phase 6) — 30 tests."""

import pytest
from django.urls import reverse

from tickets.models import TicketCustomField, TicketCustomFieldValue
from tickets.repos import custom_fields_repo


def _create_ticket(user, *, org=None, status="new"):
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title="Custom field test", description="Test description.",
        pathway="issue", service_line="", status=status, urgency="medium",
        requester_id=user.id,
        organization_id=org.id if org else user.organization_id,
        opened_on_behalf=False,
    )
    return tickets_repo.create_ticket(draft, actor_id=user.id)


# ── Field CRUD ──────────────────────────────────────────────────────


@pytest.mark.django_db
class TestFieldCRUD:
    def test_create_text_field(self, staff_user):
        f = custom_fields_repo.create_field(name="Region", field_type="text", created_by_id=staff_user.id)
        assert f.name == "Region"
        assert f.field_type == "text"

    def test_create_number_field(self, staff_user):
        f = custom_fields_repo.create_field(name="Score", field_type="number", created_by_id=staff_user.id)
        assert f.field_type == "number"

    def test_create_dropdown_field(self, staff_user):
        f = custom_fields_repo.create_field(
            name="Priority", field_type="dropdown",
            options=["P0", "P1", "P2"], created_by_id=staff_user.id,
        )
        assert f.options == ["P0", "P1", "P2"]

    def test_create_checkbox_field(self, staff_user):
        f = custom_fields_repo.create_field(name="VIP", field_type="checkbox", created_by_id=staff_user.id)
        assert f.field_type == "checkbox"

    def test_create_date_field(self, staff_user):
        f = custom_fields_repo.create_field(name="Target", field_type="date", created_by_id=staff_user.id)
        assert f.field_type == "date"

    def test_update_field(self, staff_user):
        f = custom_fields_repo.create_field(name="Old", field_type="text", created_by_id=staff_user.id)
        updated = custom_fields_repo.update_field(f.id, name="New", show_on_card=True)
        assert updated.name == "New"
        assert updated.show_on_card

    def test_delete_field(self, staff_user):
        f = custom_fields_repo.create_field(name="Del", field_type="text", created_by_id=staff_user.id)
        custom_fields_repo.delete_field(f.id)
        assert not TicketCustomField.objects.filter(id=f.id).exists()

    def test_list_fields(self, staff_user):
        custom_fields_repo.create_field(name="A", field_type="text", created_by_id=staff_user.id)
        custom_fields_repo.create_field(name="B", field_type="number", created_by_id=staff_user.id)
        fields = custom_fields_repo.list_fields()
        names = [f.name for f in fields]
        assert "A" in names and "B" in names

    def test_duplicate_name_fails(self, staff_user):
        custom_fields_repo.create_field(name="Dup", field_type="text", created_by_id=staff_user.id)
        with pytest.raises(Exception):
            custom_fields_repo.create_field(name="Dup", field_type="text", created_by_id=staff_user.id)

    def test_same_name_different_org(self, staff_user, org, second_org):
        f1 = custom_fields_repo.create_field(name="Same", field_type="text", organization_id=org.id, created_by_id=staff_user.id)
        f2 = custom_fields_repo.create_field(name="Same", field_type="text", organization_id=second_org.id, created_by_id=staff_user.id)
        assert f1.id != f2.id

    def test_org_scoped_list(self, staff_user, org):
        custom_fields_repo.create_field(name="Global", field_type="text", created_by_id=staff_user.id)
        custom_fields_repo.create_field(name="OrgOnly", field_type="text", organization_id=org.id, created_by_id=staff_user.id)
        fields = custom_fields_repo.list_fields(organization_id=org.id)
        names = [f.name for f in fields]
        assert "Global" in names and "OrgOnly" in names


# ── Value CRUD ──────────────────────────────────────────────────────


@pytest.mark.django_db
class TestValueCRUD:
    def test_set_text_value(self, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        f = custom_fields_repo.create_field(name="Region", field_type="text", created_by_id=staff_user.id)
        v = custom_fields_repo.set_value(ticket_id=t.id, field_id=f.id, value_text="APAC", set_by_id=staff_user.id)
        assert v.value_text == "APAC"
        assert v.display_value == "APAC"

    def test_set_number_value(self, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        f = custom_fields_repo.create_field(name="Score", field_type="number", created_by_id=staff_user.id)
        v = custom_fields_repo.set_value(ticket_id=t.id, field_id=f.id, value_number=42.5, set_by_id=staff_user.id)
        assert v.value_number == 42.5

    def test_set_checkbox_value(self, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        f = custom_fields_repo.create_field(name="VIP", field_type="checkbox", created_by_id=staff_user.id)
        v = custom_fields_repo.set_value(ticket_id=t.id, field_id=f.id, value_boolean=True, set_by_id=staff_user.id)
        assert v.value_boolean is True
        assert v.display_value == "Yes"

    def test_update_value(self, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        f = custom_fields_repo.create_field(name="Region", field_type="text", created_by_id=staff_user.id)
        custom_fields_repo.set_value(ticket_id=t.id, field_id=f.id, value_text="APAC", set_by_id=staff_user.id)
        v = custom_fields_repo.set_value(ticket_id=t.id, field_id=f.id, value_text="EMEA", set_by_id=staff_user.id)
        assert v.value_text == "EMEA"

    def test_get_ticket_values(self, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        f1 = custom_fields_repo.create_field(name="A", field_type="text", created_by_id=staff_user.id)
        f2 = custom_fields_repo.create_field(name="B", field_type="text", created_by_id=staff_user.id)
        custom_fields_repo.set_value(ticket_id=t.id, field_id=f1.id, value_text="X", set_by_id=staff_user.id)
        custom_fields_repo.set_value(ticket_id=t.id, field_id=f2.id, value_text="Y", set_by_id=staff_user.id)
        vals = custom_fields_repo.get_ticket_values(t.id)
        assert len(vals) == 2

    def test_get_ticket_values_map(self, staff_user, org):
        t1 = _create_ticket(staff_user, org=org)
        t2 = _create_ticket(staff_user, org=org)
        f = custom_fields_repo.create_field(name="Map", field_type="text", created_by_id=staff_user.id)
        custom_fields_repo.set_value(ticket_id=t1.id, field_id=f.id, value_text="Val", set_by_id=staff_user.id)
        vmap = custom_fields_repo.get_ticket_values_map([t1.id, t2.id])
        assert str(t1.id) in vmap
        assert str(t2.id) not in vmap

    def test_cascade_delete(self, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        f = custom_fields_repo.create_field(name="Cascade", field_type="text", created_by_id=staff_user.id)
        custom_fields_repo.set_value(ticket_id=t.id, field_id=f.id, value_text="X", set_by_id=staff_user.id)
        custom_fields_repo.delete_field(f.id)
        assert TicketCustomFieldValue.objects.filter(field_id=f.id).count() == 0


# ── View Tests ──────────────────────────────────────────────────────


@pytest.mark.django_db
class TestCustomFieldViews:
    def test_management_requires_login(self, client):
        response = client.get(reverse("custom_field_management"))
        assert response.status_code == 302

    def test_management_staff_only(self, authenticated_client):
        response = authenticated_client.get(reverse("custom_field_management"))
        assert response.status_code == 403

    def test_management_list(self, staff_authenticated_client, staff_user):
        custom_fields_repo.create_field(name="Vis", field_type="text", created_by_id=staff_user.id)
        response = staff_authenticated_client.get(reverse("custom_field_management"))
        assert response.status_code == 200
        assert "Vis" in response.content.decode()

    def test_management_create(self, staff_authenticated_client):
        response = staff_authenticated_client.post(reverse("custom_field_management"), {
            "name": "NewField", "field_type": "text",
        })
        assert response.status_code == 302
        assert TicketCustomField.objects.filter(name="NewField").exists()

    def test_set_value_success(self, staff_authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        f = custom_fields_repo.create_field(name="SetMe", field_type="text", created_by_id=staff_user.id)
        response = staff_authenticated_client.post(
            reverse("custom_field_value_set", kwargs={"ref": t.reference_number, "field_id": f.id}),
            {"value_text": "Hello"},
        )
        assert response.status_code == 302
        assert TicketCustomFieldValue.objects.filter(ticket_id=t.id, field_id=f.id).exists()

    def test_set_value_staff_only(self, authenticated_client, staff_user, org):
        t = _create_ticket(staff_user, org=org)
        f = custom_fields_repo.create_field(name="NoAccess", field_type="text", created_by_id=staff_user.id)
        response = authenticated_client.post(
            reverse("custom_field_value_set", kwargs={"ref": t.reference_number, "field_id": f.id}),
        )
        assert response.status_code == 403


# ── Board Integration ───────────────────────────────────────────────


@pytest.mark.django_db
class TestBoardCustomFieldIntegration:
    def test_board_has_custom_values_map(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        assert "custom_values_map" in response.context

    def test_set_value_eventlog(self, staff_authenticated_client, staff_user, org):
        from tickets.models import EventLog
        t = _create_ticket(staff_user, org=org)
        f = custom_fields_repo.create_field(name="Logged", field_type="text", created_by_id=staff_user.id)
        staff_authenticated_client.post(
            reverse("custom_field_value_set", kwargs={"ref": t.reference_number, "field_id": f.id}),
            {"value_text": "Test"},
        )
        assert EventLog.objects.filter(ticket_id=t.id, action="custom_field_updated").count() == 1

    def test_set_value_not_found_ticket(self, staff_authenticated_client, staff_user):
        from uuid import uuid4
        f = custom_fields_repo.create_field(name="NF", field_type="text", created_by_id=staff_user.id)
        response = staff_authenticated_client.post(
            reverse("custom_field_value_set", kwargs={"ref": 99999999, "field_id": f.id}),
        )
        assert response.status_code == 404

    def test_management_create_dropdown(self, staff_authenticated_client):
        response = staff_authenticated_client.post(reverse("custom_field_management"), {
            "name": "Priority", "field_type": "dropdown", "options": "P0, P1, P2",
        })
        assert response.status_code == 302
        f = TicketCustomField.objects.get(name="Priority")
        assert f.options == ["P0", "P1", "P2"]

    def test_global_duplicate_field(self, staff_user):
        custom_fields_repo.create_field(name="Global", field_type="text", created_by_id=staff_user.id)
        with pytest.raises(Exception):
            custom_fields_repo.create_field(name="Global", field_type="text", created_by_id=staff_user.id)

    def test_board_has_all_custom_fields(self, staff_authenticated_client, org, staff_user):
        _create_ticket(staff_user, org=org)
        custom_fields_repo.create_field(name="BoardField", field_type="text", created_by_id=staff_user.id)
        response = staff_authenticated_client.get(reverse("kanban_board"))
        assert "all_custom_fields" in response.context
