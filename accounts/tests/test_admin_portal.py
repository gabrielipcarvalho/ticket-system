"""Tests for admin portal: pending users, user management, team management."""

import pytest
from django.urls import reverse

from accounts.models import User
from tickets.models import Organization, Ticket


# ─────────────────────────────────────────────────────────────────────
# Pending Users: Access
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestPendingAccess:
    def test_requires_login(self, client):
        url = reverse("pending_users")
        resp = client.get(url)
        assert resp.status_code == 302
        assert "/accounts/login/" in resp.url

    def test_end_user_forbidden(self, authenticated_client):
        url = reverse("pending_users")
        resp = authenticated_client.get(url)
        assert resp.status_code == 403

    def test_staff_can_access(self, staff_authenticated_client):
        url = reverse("pending_users")
        resp = staff_authenticated_client.get(url)
        assert resp.status_code == 200


# ─────────────────────────────────────────────────────────────────────
# Pending Users: Content
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestPendingContent:
    def test_shows_inactive_users(self, staff_authenticated_client, inactive_user):
        url = reverse("pending_users")
        resp = staff_authenticated_client.get(url)
        assert resp.status_code == 200
        assert b"inactive@testcorp.example.com" in resp.content

    def test_empty_state(self, staff_authenticated_client):
        url = reverse("pending_users")
        resp = staff_authenticated_client.get(url)
        assert resp.status_code == 200
        assert b"No pending users" in resp.content

    def test_approve_activates_user(self, staff_authenticated_client, inactive_user):
        url = reverse("approve_user", kwargs={"user_id": inactive_user.id})
        resp = staff_authenticated_client.post(url)
        assert resp.status_code == 302
        inactive_user.refresh_from_db()
        assert inactive_user.is_active is True


# ─────────────────────────────────────────────────────────────────────
# Approve / Reject
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestApproveReject:
    def test_approve_works(self, staff_authenticated_client, inactive_user):
        url = reverse("approve_user", kwargs={"user_id": inactive_user.id})
        resp = staff_authenticated_client.post(url)
        assert resp.status_code == 302
        inactive_user.refresh_from_db()
        assert inactive_user.is_active is True

    def test_reject_works_no_tickets(self, staff_authenticated_client, inactive_user):
        uid = inactive_user.id
        url = reverse("reject_user", kwargs={"user_id": uid})
        resp = staff_authenticated_client.post(url)
        assert resp.status_code == 302
        assert not User.objects.filter(pk=uid).exists()

    def test_reject_with_tickets_shows_error(self, staff_authenticated_client, inactive_user, org):
        # Create a ticket for the inactive user
        Ticket.objects.create(
            title="Test ticket",
            description="Test",
            pathway="issue",
            reference_number=99887766,
            requester=inactive_user,
            organization=org,
        )
        url = reverse("reject_user", kwargs={"user_id": inactive_user.id})
        resp = staff_authenticated_client.post(url, follow=True)
        assert resp.status_code == 200
        assert b"Cannot reject" in resp.content
        # User should still exist
        assert User.objects.filter(pk=inactive_user.id).exists()


# ─────────────────────────────────────────────────────────────────────
# User List
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestUserList:
    def test_requires_staff(self, authenticated_client):
        url = reverse("staff_user_list")
        resp = authenticated_client.get(url)
        assert resp.status_code == 403

    def test_staff_sees_all_users(self, staff_authenticated_client, user, admin_user):
        url = reverse("staff_user_list")
        resp = staff_authenticated_client.get(url)
        assert resp.status_code == 200
        assert b"alice@testcorp.example.com" in resp.content

    def test_filter_by_role(self, staff_authenticated_client, user, admin_user):
        url = reverse("staff_user_list") + "?role=admin"
        resp = staff_authenticated_client.get(url)
        assert resp.status_code == 200
        assert b"m6r1_admin@testcorp.example.com" in resp.content
        assert b"alice@testcorp.example.com" not in resp.content

    def test_search_by_name(self, staff_authenticated_client, user):
        url = reverse("staff_user_list") + "?q=Alice"
        resp = staff_authenticated_client.get(url)
        assert resp.status_code == 200
        assert b"alice@testcorp.example.com" in resp.content


# ─────────────────────────────────────────────────────────────────────
# User Edit
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestUserEdit:
    def test_get_shows_form(self, staff_authenticated_client, user):
        url = reverse("staff_user_edit", kwargs={"user_id": user.id})
        resp = staff_authenticated_client.get(url)
        assert resp.status_code == 200
        assert b"alice@testcorp.example.com" in resp.content

    def test_post_changes_role(self, staff_authenticated_client, user):
        url = reverse("staff_user_edit", kwargs={"user_id": user.id})
        resp = staff_authenticated_client.post(url, {
            "role": "staff",
            "is_active": "on",
        })
        assert resp.status_code == 302
        user.refresh_from_db()
        assert user.role == "staff"

    def test_self_edit_guard_prevents_role_downgrade(self, staff_authenticated_client, staff_user):
        url = reverse("staff_user_edit", kwargs={"user_id": staff_user.id})
        resp = staff_authenticated_client.post(url, {
            "role": "end_user",
            "is_active": "on",
        }, follow=True)
        assert resp.status_code == 200
        assert b"cannot downgrade" in resp.content
        staff_user.refresh_from_db()
        assert staff_user.role == "staff"


# ─────────────────────────────────────────────────────────────────────
# Team Management: Access
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestTeamAccess:
    def test_requires_org_admin(self, authenticated_client):
        url = reverse("team_management")
        resp = authenticated_client.get(url)
        assert resp.status_code == 403

    def test_non_admin_forbidden(self, staff_authenticated_client):
        url = reverse("team_management")
        resp = staff_authenticated_client.get(url)
        assert resp.status_code == 403

    def test_org_admin_can_access(self, org_admin_authenticated_client, org_admin_user):
        url = reverse("team_management")
        resp = org_admin_authenticated_client.get(url)
        assert resp.status_code == 200


# ─────────────────────────────────────────────────────────────────────
# Team Management: Actions
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestTeamActions:
    def test_toggle_org_admin(self, org_admin_authenticated_client, user, org_admin_user):
        url = reverse("team_management")
        resp = org_admin_authenticated_client.post(url, {
            "action": "toggle_admin",
            "user_id": str(user.id),
            "current_value": "false",
        })
        assert resp.status_code == 302
        user.refresh_from_db()
        assert user.is_org_admin is True

    def test_toggle_active(self, org_admin_authenticated_client, user, org_admin_user):
        url = reverse("team_management")
        resp = org_admin_authenticated_client.post(url, {
            "action": "toggle_active",
            "user_id": str(user.id),
            "current_value": "true",
        })
        assert resp.status_code == 302
        user.refresh_from_db()
        assert user.is_active is False

    def test_self_toggle_admin_prevented(self, org_admin_authenticated_client, org_admin_user):
        url = reverse("team_management")
        resp = org_admin_authenticated_client.post(url, {
            "action": "toggle_admin",
            "user_id": str(org_admin_user.id),
            "current_value": "true",
        }, follow=True)
        assert resp.status_code == 200
        assert b"cannot change your own admin status" in resp.content
        org_admin_user.refresh_from_db()
        assert org_admin_user.is_org_admin is True
