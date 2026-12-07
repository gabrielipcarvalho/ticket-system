import pytest
from django.urls import reverse

from accounts.models import User
from tickets.models import Organization


@pytest.mark.django_db
class TestLogin:
    def test_login_get_renders_form(self, client):
        response = client.get(reverse("login"))
        assert response.status_code == 200

    def test_login_valid_credentials(self, client, user):
        response = client.post(reverse("login"), {"username": "alice@testcorp.example.com", "password": "testpass123"})
        assert response.status_code == 302
        assert response.url == "/tickets/"

    def test_login_invalid_credentials(self, client, user):
        response = client.post(reverse("login"), {"username": "alice@testcorp.example.com", "password": "wrongpassword"})
        assert response.status_code == 200
        content = response.content.decode()
        assert "Invalid email or password." in content

    def test_login_inactive_user(self, client):
        User.objects.create_user(
            email="inactive@testcorp.example.com",
            password="testpass123",
            first_name="Inactive",
            last_name="User",
            is_active=False,
        )
        response = client.post(reverse("login"), {"username": "inactive@testcorp.example.com", "password": "testpass123"})
        assert response.status_code == 200


@pytest.mark.django_db
class TestLogout:
    def test_logout_post(self, authenticated_client):
        response = authenticated_client.post(reverse("logout"))
        assert response.status_code == 302
        assert response.url == reverse("landing")

    def test_logout_get_rejected(self, authenticated_client):
        response = authenticated_client.get(reverse("logout"))
        assert response.status_code == 405


@pytest.mark.django_db
class TestAuthRequired:
    def test_tickets_requires_auth(self, client):
        response = client.get("/tickets/")
        assert response.status_code == 302
        assert "/accounts/login/" in response.url
        assert "next=/tickets/" in response.url


@pytest.mark.django_db
class TestWorkspaceEntry:
    def test_get_renders_form(self, client):
        response = client.get(reverse("workspace_entry"))
        assert response.status_code == 200

    def test_valid_slug_redirects(self, client, org):
        response = client.post(reverse("workspace_entry"), {"slug": org.slug})
        assert response.status_code == 302
        assert f"/w/{org.slug}/" in response.url

    def test_invalid_slug_shows_error(self, client):
        response = client.post(reverse("workspace_entry"), {"slug": "nonexistent"})
        assert response.status_code == 200
        assert "not found" in response.content.decode().lower()

    def test_inactive_org_shows_error(self, client, db):
        Organization.objects.create(name="Inactive", slug="inactive", tier="client", is_active=False)
        response = client.post(reverse("workspace_entry"), {"slug": "inactive"})
        assert response.status_code == 200
        assert "not found" in response.content.decode().lower()

    def test_empty_slug_shows_error(self, client):
        response = client.post(reverse("workspace_entry"), {"slug": ""})
        assert response.status_code == 200
        assert "enter a workspace" in response.content.decode().lower()


@pytest.mark.django_db
class TestWorkspaceHub:
    def test_renders_org_name(self, client, org):
        response = client.get(reverse("workspace_hub", args=[org.slug]))
        assert response.status_code == 200
        assert org.name in response.content.decode()

    def test_nonexistent_slug_404(self, client):
        response = client.get(reverse("workspace_hub", args=["nonexistent"]))
        assert response.status_code == 404

    def test_authenticated_user_redirects(self, authenticated_client, org):
        response = authenticated_client.get(reverse("workspace_hub", args=[org.slug]))
        assert response.status_code == 302


@pytest.mark.django_db
class TestWorkspaceLogin:
    def test_get_renders_form(self, client, org):
        response = client.get(reverse("workspace_login", args=[org.slug]))
        assert response.status_code == 200

    def test_valid_credentials(self, client, user, org):
        response = client.post(reverse("workspace_login", args=[org.slug]), {
            "username": user.email,
            "password": "testpass123",
        })
        assert response.status_code == 302

    def test_invalid_credentials(self, client, org):
        response = client.post(reverse("workspace_login", args=[org.slug]), {
            "username": "wrong@email.example.com",
            "password": "wrongpass",
        })
        assert response.status_code == 200

    def test_nonexistent_slug_404(self, client):
        response = client.get(reverse("workspace_login", args=["nonexistent"]))
        assert response.status_code == 404

    def test_authenticated_user_redirects(self, authenticated_client, org):
        response = authenticated_client.get(reverse("workspace_login", args=[org.slug]))
        assert response.status_code == 302


@pytest.mark.django_db
class TestWorkspaceSignup:
    def test_matching_domain_creates_active_user(self, client, org):
        response = client.post(reverse("workspace_signup", args=[org.slug]), {
            "email": "newuser@testcorp.example.com",
            "first_name": "New",
            "last_name": "User",
            "password1": "SecurePass123!",
            "password2": "SecurePass123!",
        })
        assert response.status_code == 302
        user = User.objects.get(email="newuser@testcorp.example.com")
        assert user.is_active is True
        assert user.organization == org

    def test_mismatching_domain_creates_inactive_user(self, client, org):
        response = client.post(reverse("workspace_signup", args=[org.slug]), {
            "email": "outsider@example.net",
            "first_name": "Out",
            "last_name": "Sider",
            "password1": "SecurePass123!",
            "password2": "SecurePass123!",
        })
        assert response.status_code == 302
        assert "pending" in response.url
        user = User.objects.get(email="outsider@example.net")
        assert user.is_active is False
        assert user.organization == org

    def test_empty_domains_creates_inactive_user(self, client, db):
        open_org = Organization.objects.create(
            name="Open Org", slug="openorg", tier="client",
            allowed_email_domains=[],
        )
        response = client.post(reverse("workspace_signup", args=["openorg"]), {
            "email": "anyone@anywhere.example.com",
            "first_name": "Any",
            "last_name": "One",
            "password1": "SecurePass123!",
            "password2": "SecurePass123!",
        })
        assert response.status_code == 302
        assert "pending" in response.url
        user = User.objects.get(email="anyone@anywhere.example.com")
        assert user.is_active is False

    def test_wg_signup_matching_domain_gets_staff_role(self, client, db):
        operator_org, _ = Organization.objects.get_or_create(
            slug="support",
            defaults={
                "name": "Example Co Support",
                "tier": "client",
                "allowed_email_domains": ["example.com"],
            },
        )
        response = client.post(reverse("workspace_signup", args=["support"]), {
            "email": "newdev@example.com",
            "first_name": "New",
            "last_name": "Dev",
            "password1": "SecurePass123!",
            "password2": "SecurePass123!",
        })
        assert response.status_code == 302
        user = User.objects.get(email="newdev@example.com")
        assert user.is_active is True
        assert user.role == "staff"
        assert user.organization == operator_org

    def test_wg_signup_mismatching_domain_stays_end_user(self, client, db):
        Organization.objects.get_or_create(
            slug="support",
            defaults={
                "name": "Example Co Support",
                "tier": "client",
                "allowed_email_domains": ["example.com"],
            },
        )
        response = client.post(reverse("workspace_signup", args=["support"]), {
            "email": "outsider@example.net",
            "first_name": "Out",
            "last_name": "Sider",
            "password1": "SecurePass123!",
            "password2": "SecurePass123!",
        })
        assert response.status_code == 302
        assert "pending" in response.url
        user = User.objects.get(email="outsider@example.net")
        assert user.is_active is False
        assert user.role == "end_user"

    def test_non_staff_org_signup_stays_end_user(self, client, org):
        response = client.post(reverse("workspace_signup", args=[org.slug]), {
            "email": "regular@testcorp.example.com",
            "first_name": "Regular",
            "last_name": "User",
            "password1": "SecurePass123!",
            "password2": "SecurePass123!",
        })
        assert response.status_code == 302
        user = User.objects.get(email="regular@testcorp.example.com")
        assert user.is_active is True
        assert user.role == "end_user"

    def test_duplicate_email_shows_error(self, client, user, org):
        response = client.post(reverse("workspace_signup", args=[org.slug]), {
            "email": user.email,
            "first_name": "Dup",
            "last_name": "User",
            "password1": "SecurePass123!",
            "password2": "SecurePass123!",
        })
        assert response.status_code == 200

    def test_nonexistent_slug_404(self, client):
        response = client.get(reverse("workspace_signup", args=["nonexistent"]))
        assert response.status_code == 404

    def test_authenticated_user_redirects(self, authenticated_client, org):
        response = authenticated_client.get(reverse("workspace_signup", args=[org.slug]))
        assert response.status_code == 302
