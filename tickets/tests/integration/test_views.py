import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from tickets.models import Attachment, EventLog, Ticket, TicketParticipant


INTAKE_V2_DEFAULTS = {
    "affected_person": "Test User",
    "desired_outcome": "Fix the broken login flow",
    "already_tried": "Cleared cache and restarted",
    "impact_scope": "one",
}


@pytest.mark.django_db
class TestPathwaySelect:
    def test_pathway_select_shows_2_cards_for_regular_user(self, authenticated_client):
        """Regular end_user sees 2 pathways (no suggestion — org admin only)."""
        response = authenticated_client.get(reverse("ticket_new"))
        assert response.status_code == 200
        content = response.content.decode()
        assert "Open a Ticket" in content
        assert "Ask a Question" in content
        assert "Make a Suggestion" not in content
        assert "Services" not in content

    def test_invalid_pathway_returns_404(self, authenticated_client):
        response = authenticated_client.get(reverse("ticket_intake", args=["invalid_pathway"]))
        assert response.status_code == 404


@pytest.mark.django_db
class TestServiceLineSelect:
    def test_non_service_line_user_redirected(self, authenticated_client):
        response = authenticated_client.get(reverse("ticket_service_line"))
        assert response.status_code == 302
        assert reverse("ticket_new") in response.url

    def test_service_line_select_renders(self, authenticated_acme_client):
        response = authenticated_acme_client.get(reverse("ticket_service_line"))
        assert response.status_code == 200
        content = response.content.decode()
        assert "Product Support" in content
        assert "IT / General Support" in content

    def test_pathway_select_with_product_shows_2_for_regular_acme_user(self, authenticated_acme_client):
        """Regular service-line org user sees 2 pathways for Product Support (no suggestion)."""
        response = authenticated_acme_client.get(
            reverse("ticket_new") + "?service_line=product"
        )
        assert response.status_code == 200
        content = response.content.decode()
        assert "Open a Ticket" in content
        assert "Ask a Question" in content
        assert "Make a Suggestion" not in content
        assert "Services" not in content

    def test_pathway_select_with_it_general_shows_4(self, authenticated_acme_client):
        response = authenticated_acme_client.get(
            reverse("ticket_new") + "?service_line=it_general"
        )
        assert response.status_code == 200
        content = response.content.decode()
        assert "Open a Ticket" in content
        assert "Services" in content

    def test_intake_persists_service_line(self, authenticated_acme_client):
        response = authenticated_acme_client.post(
            reverse("ticket_intake", args=["issue"]) + "?service_line=product",
            {
                "title": "Service line test ticket",
                "description": "Testing that service_line is persisted on the ticket.",
                "service_line": "product",
                **INTAKE_V2_DEFAULTS,
            },
        )
        assert response.status_code == 302
        ticket = Ticket.objects.get(title="Service line test ticket")
        assert ticket.service_line == "product"


@pytest.mark.django_db
class TestIntakeForm:
    @pytest.mark.parametrize("pathway", ["issue", "request", "question"])
    def test_get_renders_form_for_each_pathway(self, authenticated_client, pathway):
        response = authenticated_client.get(reverse("ticket_intake", args=[pathway]))
        assert response.status_code == 200
        assert "tickets/intake_form.html" in [t.name for t in response.templates]

    def test_suggestion_intake_blocked_for_regular_user(self, authenticated_client):
        """Regular end_user cannot access suggestion intake form."""
        response = authenticated_client.get(reverse("ticket_intake", args=["suggestion"]))
        assert response.status_code == 404

    def test_post_creates_ticket_and_redirects(self, authenticated_client, user):
        data = {"title": "Login page is broken", "description": "I cannot log in since the last update, getting a 500 error.", **INTAKE_V2_DEFAULTS}
        response = authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        assert response.status_code == 302
        ticket = Ticket.objects.get(title="Login page is broken")
        assert ticket.pathway == "issue"
        assert ticket.requester_id == user.id
        assert response.url == reverse("ticket_success", args=[ticket.reference_number])

    def test_post_request_pathway_sets_correct_pathway(self, authenticated_client):
        data = {"title": "Need VPN access", "description": "I need VPN access to work remotely from the new office.", **INTAKE_V2_DEFAULTS}
        authenticated_client.post(reverse("ticket_intake", args=["request"]), data)
        ticket = Ticket.objects.get(title="Need VPN access")
        assert ticket.pathway == "request"

    def test_creates_exactly_one_eventlog(self, authenticated_client):
        data = {"title": "Test event log", "description": "This ticket should have exactly one event log entry.", **INTAKE_V2_DEFAULTS}
        authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        ticket = Ticket.objects.get(title="Test event log")
        assert EventLog.objects.filter(ticket=ticket).count() == 1
        assert EventLog.objects.get(ticket=ticket).action == "created"

    def test_empty_title_rejects_with_error(self, authenticated_client):
        data = {"title": "", "description": "This should fail because title is empty.", **INTAKE_V2_DEFAULTS}
        response = authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        assert response.status_code == 200  # re-renders form
        assert Ticket.objects.count() == 0

    # ── Intake v2 tests (Phase 6) ────────────────────────────────────

    def test_intake_rejects_missing_affected_person(self, authenticated_client):
        data = {"title": "Missing affected", "description": "Description that is long enough to pass.", **INTAKE_V2_DEFAULTS}
        data.pop("affected_person")
        response = authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        assert response.status_code == 200
        assert Ticket.objects.filter(title="Missing affected").count() == 0

    def test_intake_rejects_missing_impact_scope(self, authenticated_client):
        data = {"title": "Missing scope", "description": "Description that is long enough to pass.", **INTAKE_V2_DEFAULTS}
        data.pop("impact_scope")
        response = authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        assert response.status_code == 200
        assert Ticket.objects.filter(title="Missing scope").count() == 0

    def test_intake_accepts_freetext_source_url(self, authenticated_client):
        data = {
            "title": "Freetext URL",
            "description": "Description that is long enough to pass.",
            **INTAKE_V2_DEFAULTS,
            "source_url": "the dashboard",
        }
        response = authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        assert response.status_code == 302
        ticket = Ticket.objects.get(title="Freetext URL")
        assert ticket.source_url == "the dashboard"

    def test_intake_persists_all_new_fields(self, authenticated_client):
        data = {
            "title": "Persists new fields",
            "description": "Description that is long enough to pass.",
            "affected_person": "Bob Smith",
            "desired_outcome": "Fix the mailbox issue",
            "already_tried": "Asked Bob to restart Outlook",
            "impact_scope": "several",
            "source_url": "https://portal.example/mail",
        }
        response = authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        assert response.status_code == 302
        ticket = Ticket.objects.get(title="Persists new fields")
        assert ticket.affected_person == "Bob Smith"
        assert ticket.desired_outcome == "Fix the mailbox issue"
        assert ticket.already_tried == "Asked Bob to restart Outlook"
        assert ticket.impact_scope == "several"
        assert ticket.source_url == "https://portal.example/mail"

    def test_intake_empty_source_url_ok(self, authenticated_client):
        data = {
            "title": "No URL",
            "description": "Description that is long enough to pass.",
            **INTAKE_V2_DEFAULTS,
        }
        response = authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        assert response.status_code == 302
        ticket = Ticket.objects.get(title="No URL")
        assert ticket.source_url == ""

    def test_intake_impact_scope_propagates_to_ai_triage(self, authenticated_client):
        """User-declared impact_scope flows to AiTriageInput (verified via mock capture)."""
        from unittest.mock import patch
        from tickets.adapters.ai_triage import NoOpTriageAdapter

        captured = {}

        def capture_adapter():
            adapter = NoOpTriageAdapter()
            original_analyze = adapter.analyze

            def spy(triage_input):
                captured["impact_scope"] = triage_input.impact_scope
                return original_analyze(triage_input)

            adapter.analyze = spy
            return adapter

        data = {
            "title": "Scope propagates",
            "description": "Description that is long enough to pass.",
            **INTAKE_V2_DEFAULTS,
            "impact_scope": "everyone",
        }
        with patch("tickets.views.get_triage_adapter", return_value=capture_adapter()):
            response = authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        assert response.status_code == 302
        assert captured.get("impact_scope") == "everyone"


@pytest.mark.django_db
class TestSuccessPage:
    def test_success_page_shows_ticket_ref(self, authenticated_client, user):
        data = {"title": "Success test", "description": "Testing the success page renders correctly.", **INTAKE_V2_DEFAULTS}
        authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        ticket = Ticket.objects.get(title="Success test")
        response = authenticated_client.get(reverse("ticket_success", args=[ticket.reference_number]))
        assert response.status_code == 200
        assert f"TK-{ticket.reference_number:08d}" in response.content.decode()

    def test_success_page_nonexistent_ref_returns_404(self, authenticated_client):
        response = authenticated_client.get(reverse("ticket_success", args=[99999]))
        assert response.status_code == 404

    def test_success_page_other_user_returns_404(self, client, user, unlinked_user):
        # Create ticket as user
        client.force_login(user)
        data = {"title": "Ownership test", "description": "This ticket belongs to user, not unlinked_user.", **INTAKE_V2_DEFAULTS}
        client.post(reverse("ticket_intake", args=["issue"]), data)
        ticket = Ticket.objects.get(title="Ownership test")
        # Try to access as unlinked_user
        client.force_login(unlinked_user)
        response = client.get(reverse("ticket_success", args=[ticket.reference_number]))
        assert response.status_code == 404


@pytest.mark.django_db
class TestTicketList:
    def test_list_shows_user_tickets(self, authenticated_client, user):
        data = {"title": "My ticket", "description": "This ticket should appear in my ticket list view.", **INTAKE_V2_DEFAULTS}
        authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        response = authenticated_client.get(reverse("ticket_list"))
        assert response.status_code == 200
        assert "My ticket" in response.content.decode()

    def test_list_excludes_other_users_tickets(self, client, user, unlinked_user):
        # Create ticket as user
        client.force_login(user)
        client.post(
            reverse("ticket_intake", args=["issue"]),
            {"title": "User A ticket", "description": "This belongs to user A only.", **INTAKE_V2_DEFAULTS},
        )
        # View list as unlinked_user — should NOT see user's ticket
        client.force_login(unlinked_user)
        response = client.get(reverse("ticket_list"))
        assert response.status_code == 200
        assert "User A ticket" not in response.content.decode()


@pytest.mark.django_db
class TestAuthRequired:
    def test_intake_views_require_auth(self, client):
        for url in [reverse("ticket_new"), reverse("ticket_intake", args=["issue"])]:
            response = client.get(url)
            assert response.status_code == 302
            assert "/accounts/login/" in response.url


@pytest.mark.django_db
class TestNoFiles:
    def test_post_without_files_succeeds(self, authenticated_client):
        data = {"title": "No files attached", "description": "This ticket has no file uploads and should still succeed.", **INTAKE_V2_DEFAULTS}
        response = authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        assert response.status_code == 302
        assert Ticket.objects.filter(title="No files attached").exists()


@pytest.mark.django_db
class TestFileValidation:
    @override_settings(STORAGE_BACKEND="local")
    def test_oversized_file_rejected(self, authenticated_client, settings):
        settings.ATTACHMENTS_MAX_BYTES = 100  # 100 bytes for test
        big_file = SimpleUploadedFile("big.txt", b"x" * 200, content_type="text/plain")
        data = {"title": "Oversized file test", "description": "This should fail because the file is too large.", **INTAKE_V2_DEFAULTS}
        response = authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {**data, "attachments": big_file},
        )
        assert response.status_code == 200  # re-renders form
        assert Ticket.objects.count() == 0

    @override_settings(STORAGE_BACKEND="local")
    def test_disallowed_mime_rejected(self, authenticated_client):
        bad_file = SimpleUploadedFile("script.exe", b"MZ", content_type="application/x-msdownload")
        data = {"title": "Bad MIME test", "description": "This should fail because .exe is not allowed.", **INTAKE_V2_DEFAULTS}
        response = authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {**data, "attachments": bad_file},
        )
        assert response.status_code == 200
        assert Ticket.objects.count() == 0

    @override_settings(STORAGE_BACKEND="local")
    def test_spoofed_content_type_rejected(self, authenticated_client):
        spoofed = SimpleUploadedFile("fake.pdf", b"MZ\x90\x00", content_type="application/pdf")
        data = {"title": "Spoof test", "description": "This file claims PDF but has EXE magic bytes.", **INTAKE_V2_DEFAULTS}
        response = authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {**data, "attachments": spoofed},
        )
        assert response.status_code == 200
        assert Ticket.objects.count() == 0

    @override_settings(STORAGE_BACKEND="local")
    def test_text_file_bypasses_magic_check(self, authenticated_client):
        txt = SimpleUploadedFile("notes.txt", b"Hello world", content_type="text/plain")
        data = {"title": "Text bypass test", "description": "Plain text should bypass magic byte check.", **INTAKE_V2_DEFAULTS}
        response = authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {**data, "attachments": txt},
        )
        assert response.status_code == 302
        assert Ticket.objects.filter(title="Text bypass test").exists()

    @override_settings(STORAGE_BACKEND="local", MAX_ATTACHMENTS_PER_TICKET=1)
    def test_too_many_files_rejected(self, authenticated_client):
        f1 = SimpleUploadedFile("a.txt", b"hello", content_type="text/plain")
        f2 = SimpleUploadedFile("b.txt", b"world", content_type="text/plain")
        data = {"title": "Too many files test", "description": "This should fail because max is 1 file.", **INTAKE_V2_DEFAULTS}
        response = authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {**data, "attachments": [f1, f2]},
        )
        assert response.status_code == 200
        assert Ticket.objects.count() == 0


@pytest.mark.django_db
class TestAttachmentsAndParticipants:
    @override_settings(STORAGE_BACKEND="local")
    def test_valid_file_creates_attachment(self, authenticated_client):
        valid_file = SimpleUploadedFile("report.pdf", b"%PDF-1.4 test content", content_type="application/pdf")
        data = {"title": "Attachment test", "description": "This ticket has a valid PDF attachment.", **INTAKE_V2_DEFAULTS}
        response = authenticated_client.post(
            reverse("ticket_intake", args=["issue"]),
            {**data, "attachments": valid_file},
        )
        assert response.status_code == 302
        ticket = Ticket.objects.get(title="Attachment test")
        attachments = Attachment.objects.filter(ticket=ticket)
        assert attachments.count() == 1
        assert attachments.first().filename == "report.pdf"
        assert attachments.first().supabase_key  # has a storage key

    def test_participant_emails_saved(self, authenticated_client):
        data = {
            "title": "Participant test",
            "description": "This ticket should have two CC participants.",
            "participant_emails": "alice@example.com, bob@example.com",
            **INTAKE_V2_DEFAULTS,
        }
        authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        ticket = Ticket.objects.get(title="Participant test")
        participants = TicketParticipant.objects.filter(ticket=ticket)
        assert participants.count() == 2
        emails = {p.email for p in participants}
        assert emails == {"alice@example.com", "bob@example.com"}

    def test_duplicate_participant_emails_deduplicated(self, authenticated_client):
        data = {
            "title": "Dedup test",
            "description": "Duplicate emails should be deduplicated silently.",
            "participant_emails": "dup@test.example.com, dup@test.example.com",
            **INTAKE_V2_DEFAULTS,
        }
        authenticated_client.post(reverse("ticket_intake", args=["issue"]), data)
        ticket = Ticket.objects.get(title="Dedup test")
        assert TicketParticipant.objects.filter(ticket=ticket).count() == 1
