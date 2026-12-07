"""Rate limiting integration tests (M8)."""
import uuid

import pytest
from django.test import override_settings
from django.urls import reverse

LOCMEM_CACHE = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
}


@pytest.mark.django_db
class TestLoginRateLimit:
    """Login endpoint: 5 POST/min."""

    @override_settings(CACHES=LOCMEM_CACHE)
    def test_login_rate_limited_after_5_posts(self, client):
        url = reverse("login")
        for _ in range(5):
            client.post(url, {"username": "x@x.example.com", "password": "wrong"})
        resp = client.post(url, {"username": "x@x.example.com", "password": "wrong"})
        assert resp.status_code == 429

    @override_settings(CACHES=LOCMEM_CACHE)
    def test_login_get_not_rate_limited(self, client):
        url = reverse("login")
        # Exhaust POST limit
        for _ in range(6):
            client.post(url, {"username": "x@x.example.com", "password": "wrong"})
        # GET should still work
        resp = client.get(url)
        assert resp.status_code == 200


@pytest.mark.django_db
class TestWorkspaceLoginRateLimit:
    """Workspace login endpoint: 5 POST/min."""

    @override_settings(CACHES=LOCMEM_CACHE)
    def test_workspace_login_rate_limited(self, client, org):
        url = reverse("workspace_login", kwargs={"slug": org.slug})
        for _ in range(5):
            client.post(url, {"username": "x@x.example.com", "password": "wrong"})
        resp = client.post(url, {"username": "x@x.example.com", "password": "wrong"})
        assert resp.status_code == 429


@pytest.mark.django_db
class TestWorkspaceSignupRateLimit:
    """Workspace signup endpoint: 3 POST/min."""

    @override_settings(CACHES=LOCMEM_CACHE)
    def test_workspace_signup_rate_limited(self, client, org):
        url = reverse("workspace_signup", kwargs={"slug": org.slug})
        for _ in range(3):
            client.post(url, {
                "email": "newuser@testcorp.example.com",
                "first_name": "A",
                "last_name": "B",
                "password1": "badpass",
                "password2": "badpass",
            })
        resp = client.post(url, {
            "email": "newuser@testcorp.example.com",
            "first_name": "A",
            "last_name": "B",
            "password1": "badpass",
            "password2": "badpass",
        })
        assert resp.status_code == 429


@pytest.mark.django_db
class TestWorkspaceEntryRateLimit:
    """Workspace entry endpoint: 10 POST/min."""

    @override_settings(CACHES=LOCMEM_CACHE)
    def test_workspace_entry_rate_limited(self, client):
        url = reverse("workspace_entry")
        for _ in range(10):
            client.post(url, {"slug": "nonexistent"})
        resp = client.post(url, {"slug": "nonexistent"})
        assert resp.status_code == 429


@pytest.mark.django_db
class TestTicketIntakeRateLimit:
    """Ticket intake endpoint: 10 POST/hour."""

    @override_settings(CACHES=LOCMEM_CACHE, STORAGE_BACKEND="local")
    def test_intake_rate_limited_after_10_posts(self, authenticated_client):
        url = reverse("ticket_intake", kwargs={"pathway": "issue"})
        for _ in range(10):
            authenticated_client.post(url, {"title": "T", "description": "D"})
        resp = authenticated_client.post(url, {"title": "T", "description": "D"})
        assert resp.status_code == 429


@pytest.mark.django_db
class TestReanalyzeRateLimit:
    """Reanalyze endpoint: 5 POST/min."""

    @override_settings(CACHES=LOCMEM_CACHE)
    def test_reanalyze_rate_limited(self, staff_authenticated_client, org):
        from accounts.models import User
        from tickets.repos import tickets_repo
        from tickets.services.create_ticket import create_ticket
        from tickets.types.dto import CreateTicketInput

        staff = User.objects.filter(role="staff").first()
        dto = CreateTicketInput(
            title="Test ticket",
            description="A test ticket for rate limit testing",
            pathway="issue",
            requester_id=staff.id,
            organization_id=org.id,
            affected_person="Test user",
            desired_outcome="Fix the rate limit bug",
            already_tried="Retried a few times",
            impact_scope="unknown",
            source_url="",
        )
        draft = create_ticket(dto)
        ticket = tickets_repo.create_ticket(draft, actor_id=staff.id)

        url = reverse("ticket_reanalyze", kwargs={"ref": ticket.reference_number})
        for _ in range(5):
            staff_authenticated_client.post(url)
        resp = staff_authenticated_client.post(url)
        assert resp.status_code == 429


@pytest.mark.django_db
class TestUnsubscribeRateLimit:
    """Unsubscribe endpoints: 20 GET/min."""

    @override_settings(CACHES=LOCMEM_CACHE)
    def test_unsubscribe_ticket_rate_limited(self, client):
        token = uuid.uuid4()
        url = reverse("unsubscribe_ticket", kwargs={"token": token})
        for _ in range(20):
            client.get(url)  # Will 404 but still counts
        resp = client.get(url)
        assert resp.status_code == 429


@pytest.mark.django_db
class Test429TemplateRenders:
    """Verify the 429 template renders with expected content."""

    @override_settings(CACHES=LOCMEM_CACHE)
    def test_429_page_content(self, client):
        url = reverse("login")
        for _ in range(5):
            client.post(url, {"username": "x@x.example.com", "password": "wrong"})
        resp = client.post(url, {"username": "x@x.example.com", "password": "wrong"})
        assert resp.status_code == 429
        content = resp.content.decode()
        assert "Too Many Requests" in content


@pytest.mark.django_db
class TestGetNotAffectedByPostLimit:
    """GET requests are unaffected by POST rate limits."""

    @override_settings(CACHES=LOCMEM_CACHE)
    def test_get_login_after_post_limit(self, client):
        url = reverse("login")
        for _ in range(6):
            client.post(url, {"username": "x@x.example.com", "password": "wrong"})
        resp = client.get(url)
        assert resp.status_code == 200
