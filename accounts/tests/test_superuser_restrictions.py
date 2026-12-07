"""Superusers are Django-admin-only — portal login, browsing, and listings refuse them."""

from uuid import uuid4

import pytest

from accounts.models import User
from tickets.repos import users_repo
from tickets.repos.errors import NotFoundError

pytestmark = pytest.mark.django_db


@pytest.fixture
def superuser(db):
    """Django superuser (no org) — the admin-only account under test."""
    return User.objects.create_superuser(
        email="root@testcorp.example.com",
        password="testpass123",
        first_name="Root",
        last_name="Admin",
    )


class TestSuperuserPortalLogin:
    def test_portal_login_rejected(self, client, superuser):
        resp = client.post(
            "/accounts/login/",
            {"username": "root@testcorp.example.com", "password": "testpass123"},
        )
        assert resp.status_code == 200
        assert "_auth_user_id" not in client.session
        errors = resp.context["form"].non_field_errors()
        assert any("cannot be used to sign in" in e for e in errors)

    def test_workspace_login_rejected(self, client, superuser, org):
        resp = client.post(
            f"/w/{org.slug}/login/",
            {"username": "root@testcorp.example.com", "password": "testpass123"},
        )
        assert resp.status_code == 200
        assert "_auth_user_id" not in client.session

    def test_wrong_password_does_not_reveal_superuser(self, client, superuser):
        resp = client.post(
            "/accounts/login/",
            {"username": "root@testcorp.example.com", "password": "wrong"},
        )
        assert resp.status_code == 200
        assert "_auth_user_id" not in client.session
        assert "cannot be used to sign in" not in resp.content.decode()

    def test_staff_login_unaffected(self, client, staff_user):
        resp = client.post(
            "/accounts/login/",
            {"username": "tech@testcorp.example.com", "password": "testpass123"},
        )
        assert resp.status_code == 302
        assert client.session["_auth_user_id"] == str(staff_user.id)


class TestSuperuserPortalSession:
    def test_portal_get_redirects_to_admin(self, client, superuser):
        client.force_login(superuser)
        resp = client.get("/tickets/")
        assert resp.status_code == 302
        assert resp.url == "/admin/"

    def test_portal_post_blocked_before_view(self, client, superuser):
        client.force_login(superuser)
        resp = client.post("/tickets/")
        assert resp.status_code == 302
        assert resp.url == "/admin/"

    def test_htmx_request_forbidden(self, client, superuser):
        client.force_login(superuser)
        resp = client.get("/tickets/", headers={"HX-Request": "true"})
        assert resp.status_code == 403

    def test_admin_stays_accessible(self, client, superuser):
        client.force_login(superuser)
        resp = client.get("/admin/")
        assert resp.status_code == 200

    def test_logout_allowed(self, client, superuser):
        client.force_login(superuser)
        resp = client.post("/accounts/logout/")
        assert resp.status_code == 302
        assert "_auth_user_id" not in client.session

    def test_staff_session_unaffected(self, staff_authenticated_client):
        resp = staff_authenticated_client.get("/tickets/queue/")
        assert resp.status_code == 200


class TestSuperuserHiddenFromPortal:
    def test_excluded_from_assignable_staff(self, superuser, staff_user):
        ids = {u.id for u in users_repo.list_staff_users()}
        assert staff_user.id in ids
        assert superuser.id not in ids

    def test_excluded_from_user_list_repo(self, superuser, staff_user):
        users, total, _, _ = users_repo.list_all_users()
        emails = {u.email for u in users}
        assert staff_user.email in emails
        assert superuser.email not in emails

    def test_excluded_from_staff_users_page(self, staff_authenticated_client, superuser):
        resp = staff_authenticated_client.get("/staff/users/")
        assert resp.status_code == 200
        assert b"root@testcorp.example.com" not in resp.content

    def test_user_edit_page_404(self, staff_authenticated_client, superuser):
        resp = staff_authenticated_client.get(f"/staff/users/{superuser.id}/edit/")
        assert resp.status_code == 404

    def test_excluded_from_mentions(self, superuser):
        results = users_repo.search_mentionable_users(
            query="root", ticket_id=uuid4(), requester_org_id=None
        )
        assert all(u.email != superuser.email for u in results)

    def test_excluded_from_org_team_list(self, org, user):
        User.objects.create_superuser(
            email="root2@testcorp.example.com",
            password="testpass123",
            organization=org,
        )
        emails = {u.email for u in users_repo.list_org_users(org.id)}
        assert user.email in emails
        assert "root2@testcorp.example.com" not in emails

    def test_inactive_superuser_hidden_from_pending(self, superuser):
        superuser.is_active = False
        superuser.save(update_fields=["is_active"])
        assert users_repo.count_pending_users() == 0
        assert all(u.id != superuser.id for u in users_repo.list_pending_users())

    def test_inactive_superuser_cannot_be_approved_or_rejected(self, superuser):
        superuser.is_active = False
        superuser.save(update_fields=["is_active"])
        with pytest.raises(NotFoundError):
            users_repo.approve_user(superuser.id)
        with pytest.raises(NotFoundError):
            users_repo.reject_user(superuser.id)
        assert User.objects.filter(pk=superuser.id).exists()

    def test_org_superuser_cannot_be_toggled(self, org):
        su = User.objects.create_superuser(
            email="root3@testcorp.example.com",
            password="testpass123",
            organization=org,
        )
        with pytest.raises(NotFoundError):
            users_repo.toggle_user_active(su.id, org.id, False)
        with pytest.raises(NotFoundError):
            users_repo.toggle_org_admin(su.id, org.id, True)

    def test_org_admin_superuser_not_listed_as_org_admin(self, org):
        su = User.objects.create_superuser(
            email="root4@testcorp.example.com",
            password="testpass123",
            organization=org,
        )
        User.objects.filter(pk=su.id).update(is_org_admin=True)
        assert all(u.id != su.id for u in users_repo.list_org_admins(org.id))
