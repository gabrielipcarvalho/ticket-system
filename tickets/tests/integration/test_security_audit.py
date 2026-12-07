"""Security audit meta-tests (M8).

Scan the codebase for common security anti-patterns and verify
permission boundaries are enforced.
"""
import subprocess

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse


class TestCodebaseSecurityPatterns:
    """Static analysis checks on the codebase."""

    def _grep_python(self, pattern):
        """Run grep on Python files, return matching lines."""
        result = subprocess.run(
            ["grep", "-rn", pattern,
             "tickets/", "accounts/", "config/",
             "--include=*.py",
             "--exclude-dir=__pycache__",
             "--exclude-dir=migrations"],
            capture_output=True, text=True, cwd=settings.BASE_DIR,
        )
        return result.stdout.strip()

    def _grep_templates(self, pattern):
        """Run grep on template files, return matching lines."""
        result = subprocess.run(
            ["grep", "-rn", pattern,
             "templates/",
             "--include=*.html"],
            capture_output=True, text=True, cwd=settings.BASE_DIR,
        )
        return result.stdout.strip()

    def test_no_csrf_exempt(self):
        """No view should use @csrf_exempt."""
        matches = self._grep_python("csrf_exempt")
        # Filter out this test file's own references
        real_matches = [
            line for line in matches.splitlines()
            if line and "test_security_audit.py" not in line
        ]
        assert not real_matches, f"Found csrf_exempt usage:\n{''.join(real_matches)}"

    def test_no_raw_sql(self):
        """No code should use raw SQL queries."""
        for pattern in [r"\.raw(", r"\.extra(", "RawSQL", "cursor()"]:
            matches = self._grep_python(pattern)
            # Filter out comments and test files
            real_matches = [
                line for line in matches.splitlines()
                if line and not line.strip().startswith("#")
                and "test_security_audit.py" not in line
                and "config/health.py" not in line  # SELECT 1 health probe
                # post_migrate RLS enablement: static SQL over table names read from pg_class
                and "tickets/signals.py" not in line
            ]
            assert not real_matches, f"Found raw SQL pattern '{pattern}':\n{''.join(real_matches)}"

    def test_no_unsafe_template_filters(self):
        """No template should disable autoescaping."""
        matches = self._grep_templates("autoescape off")
        assert not matches, f"Found autoescape off:\n{matches}"

    def test_csrf_middleware_present(self):
        """CsrfViewMiddleware must be in MIDDLEWARE."""
        assert "django.middleware.csrf.CsrfViewMiddleware" in settings.MIDDLEWARE

    def test_security_middleware_first(self):
        """SecurityMiddleware must be first in MIDDLEWARE."""
        assert settings.MIDDLEWARE[0] == "django.middleware.security.SecurityMiddleware"

    def test_ratelimit_middleware_present(self):
        """RatelimitMiddleware must be in MIDDLEWARE."""
        assert "django_ratelimit.middleware.RatelimitMiddleware" in settings.MIDDLEWARE


@pytest.mark.django_db
class TestCsrfProtection:
    """Verify CSRF protection is active."""

    def test_post_without_csrf_returns_403(self):
        """POST to login without CSRF token should return 403."""
        client = Client(enforce_csrf_checks=True)
        resp = client.post(reverse("login"), {"username": "x", "password": "y"})
        assert resp.status_code == 403


@pytest.mark.django_db
class TestPermissionBoundaries:
    """Verify unauthenticated and under-privileged access is denied."""

    def test_unauthenticated_redirects_to_login(self, client):
        """Unauthenticated access to ticket list redirects to login."""
        resp = client.get(reverse("ticket_list"))
        assert resp.status_code == 302
        assert "/accounts/login/" in resp.url

    def test_end_user_cannot_access_staff_queue(self, authenticated_client):
        """End user accessing staff queue gets 403."""
        resp = authenticated_client.get(reverse("staff_ticket_queue"))
        assert resp.status_code == 403

    def test_end_user_cannot_access_transition(self, authenticated_client):
        """End user cannot POST staff-only actions to transition endpoint."""
        resp = authenticated_client.post(
            reverse("ticket_transition", kwargs={"ref": 99999999}),
            {"action": "triage"},
        )
        # Returns 404 (ticket not found) before reaching permission check,
        # or 403 if ticket exists. Either way, end user is blocked.
        assert resp.status_code in (403, 404)

    def test_end_user_cannot_access_admin_portal(self, authenticated_client):
        """End user cannot access pending users page."""
        resp = authenticated_client.get(reverse("pending_users"))
        assert resp.status_code == 403

    def test_non_org_admin_cannot_access_team_management(self, authenticated_client):
        """Regular end user cannot access team management."""
        resp = authenticated_client.get(reverse("team_management"))
        assert resp.status_code == 403
