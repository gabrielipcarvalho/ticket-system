"""Phase 5 pathway removal tests — ensure 'suggestion' ticket pathway is blocked."""

import secrets

import pytest
from django.urls import reverse

from tickets.constants.pathways import Pathway
from tickets.models import Ticket

pytestmark = pytest.mark.django_db


def test_pathway_select_hides_suggestion_for_staff_it_general(staff_authenticated_client):
    """Staff user on it_general falls through to the `else` branch of
    pathway_select_view (because staff is not in a service-line org). Pre-Phase-5 this
    branch appended `"suggestion"` to visible when `can_suggest=True`;
    post-Phase-5 the can_suggest logic is gone entirely.
    """
    url = reverse("ticket_new")
    r = staff_authenticated_client.get(url, {"service_line": "it_general"})
    assert r.status_code == 200
    body = r.content.decode()
    assert "Make a Suggestion" not in body
    assert "/tickets/new/suggestion/" not in body


def test_pathway_select_hides_suggestion_for_org_admin_it_general(
    org_admin_authenticated_client,
):
    """Org admin on it_general falls through to the `else` branch (not a service-line org)."""
    url = reverse("ticket_new")
    r = org_admin_authenticated_client.get(url, {"service_line": "it_general"})
    assert r.status_code == 200
    body = r.content.decode()
    assert "Make a Suggestion" not in body
    assert "/tickets/new/suggestion/" not in body


def test_pathway_select_hides_suggestion_for_staff_product(
    staff_authenticated_client,
):
    """Staff user on product: pre-Phase-5 fell through to else
    (staff is not in a service-line org), and can_suggest=True added suggestion."""
    url = reverse("ticket_new")
    r = staff_authenticated_client.get(url, {"service_line": "product"})
    assert r.status_code == 200
    body = r.content.decode()
    assert "Make a Suggestion" not in body
    assert "/tickets/new/suggestion/" not in body


def test_pathway_select_hides_suggestion_for_org_admin_no_service_line(
    org_admin_authenticated_client,
):
    """Org admin with no service_line: falls through to else branch."""
    url = reverse("ticket_new")
    r = org_admin_authenticated_client.get(url)
    assert r.status_code == 200
    body = r.content.decode()
    assert "Make a Suggestion" not in body
    assert "/tickets/new/suggestion/" not in body


def test_suggestion_intake_url_returns_404(staff_authenticated_client):
    """Direct GET to /tickets/new/suggestion/ hard-blocks with Http404."""
    r = staff_authenticated_client.get("/tickets/new/suggestion/")
    assert r.status_code == 404


def test_existing_suggestion_pathway_tickets_still_render_label(
    staff_authenticated_client, acme_org, staff_user,
):
    """Legacy tickets with pathway='suggestion' in the DB must still render
    correctly after Phase 5. The Pathway enum value is retained (§E.3) so
    the pathway_label template filter resolves cleanly.
    """
    t = Ticket.objects.create(
        requester=staff_user,
        organization=acme_org,
        title="legacy suggestion ticket",
        description="test legacy body",
        pathway="suggestion",
        status="new",
        reference_number=secrets.randbelow(90000000) + 10000000,
    )
    r = staff_authenticated_client.get(
        reverse("ticket_detail", kwargs={"ref": t.reference_number}),
    )
    assert r.status_code == 200
    assert b"legacy suggestion ticket" in r.content


def test_pathway_enum_still_contains_suggestion():
    """Regression guard: the Pathway enum retains 'suggestion' for legacy DB row compat."""
    assert "suggestion" in {p.value for p in Pathway}


def test_cannot_create_suggestion_ticket_via_POST_crafted_request(
    staff_authenticated_client,
):
    """Crafted POST to /tickets/new/suggestion/ also 404s — the Http404 block
    fires before any form handling."""
    r = staff_authenticated_client.post("/tickets/new/suggestion/", {
        "title": "should not work",
        "body": "malicious",
    })
    assert r.status_code == 404
