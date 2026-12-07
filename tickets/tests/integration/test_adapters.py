"""
Tests for adapter Protocol contracts and stub implementations.

These verify that concrete adapters satisfy their Protocol interfaces
and that stub/mock implementations behave correctly.
"""

import uuid

import pytest

from tickets.adapters.ai_triage import (
    AiTriageAdapter,
    MockTriageAdapter,
    NoOpTriageAdapter,
    OpenAiTriageAdapter,
    get_triage_adapter,
)
from tickets.adapters.notifications import (
    ConsoleNotificationsAdapter,
    NotificationsAdapter,
    get_notifications_adapter,
)
from tickets.adapters.storage import (
    DisallowedContentTypeError,
    FileTooLargeError,
    LocalStorageAdapter,
    StorageAdapter,
    StorageError,
    _validate_upload,
)
from tickets.types.ai_triage_dto import AiTriageInput, AiTriageResult
from tickets.types.notification_dto import NotificationPayload, NotificationRecipient


# ─────────────────────────────────────────────────────────────────────
# Protocol conformance checks
# ─────────────────────────────────────────────────────────────────────


class TestProtocolConformance:

    def test_local_storage_satisfies_protocol(self):
        assert isinstance(LocalStorageAdapter(), StorageAdapter)

    def test_noop_triage_satisfies_protocol(self):
        assert isinstance(NoOpTriageAdapter(), AiTriageAdapter)

    def test_mock_triage_satisfies_protocol(self):
        assert isinstance(MockTriageAdapter(), AiTriageAdapter)

    def test_console_notifications_satisfies_protocol(self):
        assert isinstance(ConsoleNotificationsAdapter(), NotificationsAdapter)

    def test_sendgrid_notifications_satisfies_protocol(self):
        from tickets.adapters.notifications import SendGridNotificationsAdapter
        assert isinstance(SendGridNotificationsAdapter(), NotificationsAdapter)


# ─────────────────────────────────────────────────────────────────────
# Storage adapter tests (LocalStorageAdapter)
# ─────────────────────────────────────────────────────────────────────


class TestLocalStorageAdapter:

    @pytest.fixture(autouse=True)
    def setup_adapter(self, tmp_path, settings):
        settings.BASE_DIR = str(tmp_path)
        settings.ATTACHMENTS_MAX_BYTES = 1024
        settings.ATTACHMENTS_ALLOWED_CONTENT_TYPES = [
            "text/plain", "application/pdf",
        ]
        self.adapter = LocalStorageAdapter()

    def test_upload_returns_key(self):
        key = self.adapter.upload(
            b"hello world",
            key_hint="test.txt",
            content_type="text/plain",
        )
        assert key.endswith(".txt")
        assert len(key) > 4  # uuid + extension

    def test_upload_enforces_max_size(self):
        with pytest.raises(FileTooLargeError):
            self.adapter.upload(
                b"x" * 2048,
                key_hint="big.txt",
                content_type="text/plain",
            )

    def test_upload_enforces_content_type(self):
        with pytest.raises(DisallowedContentTypeError):
            self.adapter.upload(
                b"data",
                key_hint="evil.exe",
                content_type="application/x-executable",
            )

    def test_get_signed_url_returns_file_url(self):
        key = self.adapter.upload(
            b"content",
            key_hint="doc.txt",
            content_type="text/plain",
        )
        url = self.adapter.get_signed_url(key)
        assert url.startswith("file://")
        assert key in url

    def test_delete_removes_file(self):
        key = self.adapter.upload(
            b"delete me",
            key_hint="remove.txt",
            content_type="text/plain",
        )
        self.adapter.delete(key)

        # File should be gone — signed URL path won't exist
        from pathlib import Path
        assert not (Path(self.adapter._base_dir) / key).exists()

    def test_cleanup_removes_all(self):
        self.adapter.upload(b"a", key_hint="a.txt", content_type="text/plain")
        self.adapter.upload(b"b", key_hint="b.txt", content_type="text/plain")
        self.adapter.cleanup()

        from pathlib import Path
        files = list(Path(self.adapter._base_dir).iterdir())
        assert len(files) == 0

    def test_delete_rejects_path_traversal(self):
        with pytest.raises(StorageError, match="path traversal"):
            self.adapter.delete("../outside.txt")


# ─────────────────────────────────────────────────────────────────────
# Upload validation tests (shared guardrails)
# ─────────────────────────────────────────────────────────────────────


class TestUploadValidation:

    def test_validate_upload_passes_valid(self, settings):
        settings.ATTACHMENTS_MAX_BYTES = 1024
        settings.ATTACHMENTS_ALLOWED_CONTENT_TYPES = ["text/plain"]
        _validate_upload(b"hello", "text/plain")  # should not raise

    def test_validate_upload_rejects_oversized(self, settings):
        settings.ATTACHMENTS_MAX_BYTES = 10
        settings.ATTACHMENTS_ALLOWED_CONTENT_TYPES = []
        with pytest.raises(FileTooLargeError) as exc_info:
            _validate_upload(b"x" * 20, "text/plain")
        assert exc_info.value.size == 20
        assert exc_info.value.max_size == 10

    def test_validate_upload_rejects_bad_content_type(self, settings):
        settings.ATTACHMENTS_MAX_BYTES = 1024
        settings.ATTACHMENTS_ALLOWED_CONTENT_TYPES = ["text/plain"]
        with pytest.raises(DisallowedContentTypeError) as exc_info:
            _validate_upload(b"data", "application/x-evil")
        assert exc_info.value.content_type == "application/x-evil"

    def test_validate_upload_allows_all_when_no_allowlist(self, settings):
        settings.ATTACHMENTS_MAX_BYTES = 1024
        settings.ATTACHMENTS_ALLOWED_CONTENT_TYPES = []
        _validate_upload(b"data", "anything/goes")  # should not raise


# ─────────────────────────────────────────────────────────────────────
# AI Triage adapter tests
# ─────────────────────────────────────────────────────────────────────


class TestNoOpTriageAdapter:

    def test_returns_none(self):
        adapter = NoOpTriageAdapter()
        inp = AiTriageInput(
            ticket_id=uuid.uuid4(),
            title="Test",
            description="Test description for the AI triage adapter.",
            pathway="issue",
        )
        assert adapter.analyze(inp) is None


class TestMockTriageAdapter:

    def test_returns_deterministic_result(self):
        adapter = MockTriageAdapter()
        inp = AiTriageInput(
            ticket_id=uuid.uuid4(),
            title="Test",
            description="Test description for the mock triage adapter.",
            pathway="issue",
        )
        result = adapter.analyze(inp)

        assert isinstance(result, AiTriageResult)
        assert result.classification.category == "product_bug"
        assert result.classification.confidence == 0.85
        assert len(result.follow_up_questions) == 1
        assert result.metadata == {"mock": True}


class TestTriageFactory:

    def test_default_returns_noop(self, settings):
        settings.AI_TRIAGE_ENABLED = False
        adapter = get_triage_adapter()
        assert isinstance(adapter, NoOpTriageAdapter)

    def test_enabled_no_key_returns_noop(self, settings):
        settings.AI_TRIAGE_ENABLED = True
        settings.AI_TRIAGE_API_KEY = ""
        adapter = get_triage_adapter()
        assert isinstance(adapter, NoOpTriageAdapter)

    def test_enabled_with_key_returns_openai(self, settings):
        settings.AI_TRIAGE_ENABLED = True
        settings.AI_TRIAGE_API_KEY = "sk-test-key-for-adapter-test"
        adapter = get_triage_adapter()
        assert isinstance(adapter, OpenAiTriageAdapter)


# ─────────────────────────────────────────────────────────────────────
# Notifications adapter tests
# ─────────────────────────────────────────────────────────────────────


def _make_test_payload(**overrides):
    """Build a valid NotificationPayload for adapter tests."""
    defaults = {
        "event_type": "ticket_created",
        "ticket_reference": "TK-00000042",
        "ticket_title": "Test ticket",
        "ticket_url": "https://support.example.com/tickets/detail/42/",
        "requester_name": "Alice Test",
        "requester_email": "alice@example.com",
        "recipients": [
            NotificationRecipient(email="alice@example.com", name="Alice"),
        ],
    }
    defaults.update(overrides)
    return NotificationPayload(**defaults)


class TestConsoleNotificationsAdapter:

    def test_send_logs_event(self, caplog):
        import logging

        with caplog.at_level(logging.INFO, logger="tickets.adapters.notifications"):
            adapter = ConsoleNotificationsAdapter()
            adapter.send(_make_test_payload())
        assert "ticket_created" in caplog.text
        assert "TK-00000042" in caplog.text

    def test_send_status_changed_logs_event(self, caplog):
        import logging

        with caplog.at_level(logging.INFO, logger="tickets.adapters.notifications"):
            adapter = ConsoleNotificationsAdapter()
            adapter.send(_make_test_payload(
                event_type="status_changed",
                old_status="new",
                new_status="triaged",
            ))
        assert "status_changed" in caplog.text


class TestNotificationsFactory:

    def test_returns_console_adapter_without_password(self, settings):
        settings.EMAIL_HOST_PASSWORD = ""
        adapter = get_notifications_adapter()
        assert isinstance(adapter, ConsoleNotificationsAdapter)
