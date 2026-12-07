"""
Integration tests for tickets/views_reporting.py (dashboard views).

Tests the 3 views: staff_dashboard, org_admin_dashboard, CSV export.
"""

import secrets
from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from tickets.models import Ticket


def _create_ticket(org, user, **overrides):
    """Helper to create a ticket with sensible defaults."""
    defaults = {
        "title": "Dashboard test ticket",
        "description": "Test description for dashboard",
        "pathway": "issue",
        "status": "new",
        "urgency": "medium",
        "requester": user,
        "organization": org,
        "reference_number": secrets.randbelow(90000000) + 10000000,
    }
    defaults.update(overrides)
    return Ticket.objects.create(**defaults)


# ── Staff Dashboard View ─────────────────────────────────────────────


@pytest.mark.django_db
class TestStaffDashboardView:
    def test_staff_can_access(self, staff_authenticated_client):
        response = staff_authenticated_client.get(reverse("staff_dashboard"))
        assert response.status_code == 200

    def test_admin_can_access(self, admin_authenticated_client):
        response = admin_authenticated_client.get(reverse("staff_dashboard"))
        assert response.status_code == 200

    def test_client_manager_can_access(self, client, client_manager_user):
        client.force_login(client_manager_user)
        response = client.get(reverse("staff_dashboard"))
        assert response.status_code == 200

    def test_end_user_forbidden(self, authenticated_client):
        response = authenticated_client.get(reverse("staff_dashboard"))
        assert response.status_code == 403

    def test_unauthenticated_redirects(self):
        client = Client()
        response = client.get(reverse("staff_dashboard"))
        assert response.status_code == 302

    def test_renders_summary_cards(self, staff_authenticated_client, org, user):
        _create_ticket(org, user, status="new")
        response = staff_authenticated_client.get(reverse("staff_dashboard"))
        assert response.status_code == 200
        assert b"Total Tickets" in response.content
        assert b"Open Tickets" in response.content
        assert b"SLA Compliance" in response.content
        assert b"Avg Resolution" in response.content

    def test_date_filter_applied(self, staff_authenticated_client, org, user):
        now = timezone.now()
        _create_ticket(org, user)
        response = staff_authenticated_client.get(reverse("staff_dashboard"), {
            "date_from": (now - timedelta(days=7)).strftime("%Y-%m-%d"),
            "date_to": now.strftime("%Y-%m-%d"),
        })
        assert response.status_code == 200

    def test_org_filter_applied(self, staff_authenticated_client, org, user):
        _create_ticket(org, user)
        response = staff_authenticated_client.get(reverse("staff_dashboard"), {
            "org": str(org.id),
        })
        assert response.status_code == 200

    def test_invalid_org_filter_ignored(self, staff_authenticated_client):
        response = staff_authenticated_client.get(reverse("staff_dashboard"), {
            "org": "not-a-uuid",
        })
        assert response.status_code == 200

    def test_invalid_date_uses_default(self, staff_authenticated_client):
        response = staff_authenticated_client.get(reverse("staff_dashboard"), {
            "date_from": "invalid-date",
        })
        assert response.status_code == 200

    def test_shows_org_filter_dropdown(self, staff_authenticated_client):
        response = staff_authenticated_client.get(reverse("staff_dashboard"))
        assert b"All Organizations" in response.content

    def test_shows_csv_export_link(self, staff_authenticated_client):
        response = staff_authenticated_client.get(reverse("staff_dashboard"))
        assert b"Export CSV" in response.content

    def test_shows_breakdown_tables(self, staff_authenticated_client, org, user):
        _create_ticket(org, user, status="new", urgency="high", category="product_bug")
        response = staff_authenticated_client.get(reverse("staff_dashboard"))
        assert b"By Status" in response.content
        assert b"By Urgency" in response.content
        assert b"By Category" in response.content
        assert b"By Organization" in response.content


# ── Org Admin Dashboard View ─────────────────────────────────────────


@pytest.mark.django_db
class TestOrgAdminDashboardView:
    def test_org_admin_can_access(self, org_admin_authenticated_client):
        response = org_admin_authenticated_client.get(reverse("org_admin_dashboard"))
        assert response.status_code == 200

    def test_end_user_forbidden(self, authenticated_client):
        response = authenticated_client.get(reverse("org_admin_dashboard"))
        assert response.status_code == 403

    def test_staff_without_org_admin_forbidden(self, staff_authenticated_client):
        response = staff_authenticated_client.get(reverse("org_admin_dashboard"))
        assert response.status_code == 403

    def test_no_org_filter_shown(self, org_admin_authenticated_client):
        response = org_admin_authenticated_client.get(reverse("org_admin_dashboard"))
        assert b"All Organizations" not in response.content

    def test_renders_summary_cards(self, org_admin_authenticated_client, org, user):
        _create_ticket(org, user, status="new")
        response = org_admin_authenticated_client.get(reverse("org_admin_dashboard"))
        assert response.status_code == 200
        assert b"Total Tickets" in response.content


# ── CSV Export View ──────────────────────────────────────────────────


@pytest.mark.django_db
class TestDashboardCsvExportView:
    def test_staff_can_export(self, staff_authenticated_client, org, user):
        _create_ticket(org, user)
        response = staff_authenticated_client.get(reverse("dashboard_csv_export"))
        assert response.status_code == 200
        assert response["Content-Type"] == "text/csv"
        assert "tickets_export.csv" in response["Content-Disposition"]

    def test_org_admin_can_export(self, org_admin_authenticated_client, org, user):
        _create_ticket(org, user)
        response = org_admin_authenticated_client.get(reverse("dashboard_csv_export"))
        assert response.status_code == 200
        assert response["Content-Type"] == "text/csv"

    def test_end_user_forbidden(self, authenticated_client):
        response = authenticated_client.get(reverse("dashboard_csv_export"))
        assert response.status_code == 403

    def test_csv_contains_header(self, staff_authenticated_client, org, user):
        _create_ticket(org, user)
        response = staff_authenticated_client.get(reverse("dashboard_csv_export"))
        content = b"".join(response.streaming_content).decode("utf-8")
        assert "Reference" in content
        assert "Title" in content
        assert "Status" in content

    def test_csv_contains_ticket_data(self, staff_authenticated_client, org, user):
        t = _create_ticket(org, user, title="CSV export test ticket")
        response = staff_authenticated_client.get(reverse("dashboard_csv_export"))
        content = b"".join(response.streaming_content).decode("utf-8")
        assert "TK-%08d" % t.reference_number in content
        assert "CSV export test ticket" in content

    def test_csv_with_date_filter(self, staff_authenticated_client, org, user):
        _create_ticket(org, user)
        now = timezone.now()
        response = staff_authenticated_client.get(reverse("dashboard_csv_export"), {
            "date_from": (now - timedelta(days=7)).strftime("%Y-%m-%d"),
            "date_to": now.strftime("%Y-%m-%d"),
        })
        assert response.status_code == 200
