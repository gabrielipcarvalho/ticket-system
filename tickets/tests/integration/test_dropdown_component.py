"""Integration tests for the custom dropdown component.

Verifies the partial replaces native <select> while preserving server-side parsing,
and exercises the disabled-options + cascade `choices_expr` rendering paths.
"""

import json
import re

import pytest
from django.urls import reverse

from tickets.models import Ticket


def _create_ticket(user, *, title="Dropdown test ticket", status="new"):
    from tickets.repos import tickets_repo
    from tickets.types.dto import TicketDraft

    draft = TicketDraft(
        title=title,
        description="Test description for dropdown component tests.",
        pathway="issue",
        service_line="",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=user.organization_id,
        opened_on_behalf=False,
    )
    ticket = tickets_repo.create_ticket(draft, actor_id=user.id)
    if status != "new":
        Ticket.objects.filter(id=ticket.id).update(
            status=status,
            category="software",
            subcategory="bug",
        )
    return Ticket.objects.get(id=ticket.id)


@pytest.mark.django_db
class TestDropdownComponent:
    def test_dropdown_renders_listbox_in_kanban_board(self, client, staff_user):
        """The kanban_board page renders the custom listbox component for column_mode/swimlane/sort."""
        client.force_login(staff_user)
        response = client.get(reverse("kanban_board"))
        assert response.status_code == 200
        body = response.content.decode("utf-8")

        # The component renders an Alpine x-data='dropdown(...)' wrapper.
        assert "x-data='dropdown(" in body or 'x-data="dropdown(' in body
        # Hidden inputs preserve the original `name` attributes.
        assert 'name="column_mode"' in body
        assert 'name="swimlane"' in body
        assert 'name="sort"' in body
        # ARIA listbox role is present on the panel.
        assert 'role="listbox"' in body

    def test_dropdown_partial_docstring_does_not_leak_into_rendered_html(self, client, staff_user):
        """Regression for production hotfix 2026-05-01: the partial's multi-line docstring
        was using `{# ... #}` syntax which Django treats as single-line only — multi-line
        {# #} blocks leak as rendered text. Switched to {% comment %}{% endcomment %}.
        """
        client.force_login(staff_user)
        response = client.get(reverse("kanban_board"))
        body = response.content.decode("utf-8")
        # None of the docstring's signal phrases should appear in the rendered output.
        assert "_dropdown.html" not in body
        assert "reusable Alpine.js custom listbox" not in body
        assert "preserves server-side form-parsing" not in body

    def test_dropdown_form_post_routes_correctly(self, client, staff_user):
        """A staff_queue filter GET still routes through the view via the dropdown's hidden-input mechanism."""
        client.force_login(staff_user)
        _create_ticket(staff_user, status="triaged")
        response = client.get(reverse("staff_ticket_queue") + "?status=triaged")
        assert response.status_code == 200

    def test_swimlane_dropdown_marks_invalid_options_disabled(self, client, staff_user):
        """When column_mode=status, the swimlane dropdown's choices array marks 'status' as disabled."""
        client.force_login(staff_user)
        response = client.get(reverse("kanban_board") + "?column_mode=status")
        assert response.status_code == 200
        body = response.content.decode("utf-8")

        # Locate the swimlane-mode block by id, then walk back to find the surrounding x-data attribute.
        idx = body.find('id="swimlane-mode"')
        assert idx >= 0, "swimlane-mode trigger not found in rendered page"
        head = body[:idx]
        x_data_start = head.rfind("x-data='dropdown(")
        if x_data_start < 0:
            x_data_start = head.rfind('x-data="dropdown(')
        assert x_data_start >= 0, "x-data='dropdown(...) wrapper not found before swimlane-mode"

        # Pull the choices JSON literal out of the x-data attribute (matches the [[...]] array).
        m = re.search(r"choices:\s*(\[\[.*?\]\])\s*,\s*selected:", body[x_data_start:])
        assert m is not None, "Could not extract choices JSON from swimlane dropdown"
        choices_json = m.group(1).replace("\\u0027", "'")
        choices = json.loads(choices_json)

        # column_mode=status → 'status' is invalid as swimlane → marked disabled (3rd elem True).
        assert ["status", "Status", True] in choices, (
            f"Expected status to be disabled in swimlane choices; got {choices}"
        )

    def test_on_change_apostrophes_are_escaped_to_avoid_attribute_break(self, client, admin_user):
        """Regression for production hotfix 2026-05-01: literal apostrophes in `on_change`
        (e.g. category dropdown's `on_change=\"subcategory = ''\"`) were rendered unescaped
        because Django marks {% with key=\"...\" %} literals as SafeString. Inside the
        single-quoted x-data='...' attribute, the unescaped ' terminated the attribute
        prematurely → Alpine couldn't parse → category dropdown rendered empty.
        Fixed by using |force_escape on `on_change`.
        """
        from tickets.models import Ticket
        from tickets.repos import tickets_repo
        from tickets.types.dto import TicketDraft
        draft = TicketDraft(
            title="Force-escape test", description="x" * 50,
            pathway="issue", status="new", urgency="low",
            requester_id=admin_user.id, organization_id=admin_user.organization_id,
        )
        ticket = tickets_repo.create_ticket(draft, actor_id=admin_user.id)
        Ticket.objects.filter(pk=ticket.id).update(
            status="in_progress", category="product_feature_request", subcategory="enhancement_improvement",
        )
        client.force_login(admin_user)
        resp = client.get(reverse("ticket_detail", kwargs={"ref": ticket.reference_number}))
        body = resp.content.decode("utf-8")
        # Apostrophes in on_change MUST be HTML-entity-escaped, not literal.
        assert "subcategory = ''" not in body  # literal — would break attribute
        assert "subcategory = &#x27;&#x27;" in body  # entity-escaped — safe inside x-data='...'

    def test_subcategory_dropdown_uses_choices_expr_for_cascade(self, client, admin_user):
        """The subcategory dropdown on ticket_detail uses choices_expr (Alpine reactive expression)."""
        ticket = _create_ticket(admin_user, status="triaged")
        client.force_login(admin_user)
        response = client.get(reverse("ticket_detail", kwargs={"ref": ticket.reference_number}))
        assert response.status_code == 200
        body = response.content.decode("utf-8")

        # The subcategory dropdown's wrapper should carry x-effect for the cascade.
        assert 'x-effect="choices = subcategories.map' in body, (
            "Subcategory dropdown missing x-effect for cascade reactivity"
        )

    def test_x_model_dropdown_emits_no_duplicate_x_effect_attributes(self, client, admin_user):
        """Regression for TK-345230530: the dropdown's x_model bidirectional sync
        previously emitted two adjacent <x-effect> attributes on the same <div>
        (parent→inner and inner→parent). Per HTML5 §13.2.6.4.43, browsers silently
        discard every duplicate attribute after the first — so only the *revert*
        effect survived, and every user click on the Category dropdown was rolled
        back to the pre-click value. The fix moves bidirectional sync into two
        $watch calls inside x-init, which renders as a single attribute. We assert
        the structural invariant directly on the rendered tag so this class of bug
        can never silently sneak back in."""
        from tickets.models import Ticket
        ticket = _create_ticket(admin_user, status="triaged")
        Ticket.objects.filter(pk=ticket.id).update(category="product_bug")
        client.force_login(admin_user)
        response = client.get(reverse("ticket_detail", kwargs={"ref": ticket.reference_number}))
        body = response.content.decode("utf-8")

        for trigger_id in ("category-select", "subcategory-select", "urgency-select"):
            idx = body.find(f'id="{trigger_id}"')
            assert idx >= 0, f"{trigger_id} not found in rendered page"
            head = body[:idx]
            div_start = head.rfind("<div x-data='dropdown(")
            if div_start < 0:
                div_start = head.rfind('<div x-data="dropdown(')
            assert div_start >= 0, f"dropdown wrapper not found before {trigger_id}"
            tag_end = body.find(">", div_start)
            div_open_tag = body[div_start : tag_end + 1]
            count = div_open_tag.count("x-effect=")
            assert count <= 1, (
                f"{trigger_id} wrapper renders {count} x-effect attributes; "
                f"browsers drop all but the first per HTML5 spec, which breaks "
                f"bidirectional sync. Tag was: {div_open_tag}"
            )

    def test_x_model_dropdown_wires_bidirectional_sync_via_watch(self, client, admin_user):
        """Regression for TK-345230530: the x_model bidirectional sync must be
        wired via $watch (which fires only on the changed side) — not via paired
        x-effect attributes, which the HTML5 parser deduplicates. Verify the
        category dropdown's x-init contains both directions as $watch callbacks."""
        from tickets.models import Ticket
        ticket = _create_ticket(admin_user, status="triaged")
        Ticket.objects.filter(pk=ticket.id).update(category="product_bug")
        client.force_login(admin_user)
        response = client.get(reverse("ticket_detail", kwargs={"ref": ticket.reference_number}))
        body = response.content.decode("utf-8")
        # inner→parent sync: write parent when `selected` changes.
        assert "$watch('selected', v => { if (category !== v) category = v;" in body
        # parent→inner sync: write `selected` when parent changes.
        assert "$watch('category', v => { if (selected !== v) selected = v;" in body
