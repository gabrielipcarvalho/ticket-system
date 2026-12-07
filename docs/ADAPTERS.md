# Adapter Layer — Architecture & Reference


---

## Overview

Adapters provide dependency-inverted interfaces to external services (storage, AI triage, notifications). All adapters follow the same pattern:

1. A `typing.Protocol` (with `@runtime_checkable`) defines the interface contract.
2. One or more concrete implementations satisfy the Protocol.
3. A factory function selects the implementation based on Django settings.

**Adapters may NOT:**
- Import from `tickets.models` or `django.db`
- Contain domain/business logic (no urgency calculation, no state transitions)
- Return Django ORM model instances

**Adapters may:**
- Import from `django.conf.settings` (for configuration)
- Raise adapter-specific exceptions
- Perform I/O (network calls, filesystem operations)

---

## StorageAdapter (`tickets/adapters/storage.py`)

### Protocol

```python
class StorageAdapter(Protocol):
    def upload(self, file_bytes: bytes, *, key_hint: str, content_type: str) -> str: ...
    def delete(self, key: str) -> None: ...
    def get_signed_url(self, key: str, *, expires_seconds: int = 900) -> str: ...
```

### Implementations

| Class | Backend | When used |
|---|---|---|
| `SupabaseStorageAdapter` | Supabase Storage bucket | `STORAGE_BACKEND = "supabase"` (default) |
| `LocalStorageAdapter` | Local filesystem (`media-dev/`) | `STORAGE_BACKEND = "local"` |

### Factory

```python
get_storage_adapter() -> StorageAdapter
```

Returns the adapter selected by `settings.STORAGE_BACKEND`.

### Guardrails (shared)

All implementations call `_validate_upload()` before writing:
- **Max file size**: `settings.ATTACHMENTS_MAX_BYTES` (default 25 MB)
- **Allowed content types**: `settings.ATTACHMENTS_ALLOWED_CONTENT_TYPES` (empty list = allow all)

Raises `FileTooLargeError` or `DisallowedContentTypeError` (both subclass `StorageError`).

### Environment Variables

| Variable | Used by | Required in production |
|---|---|---|
| `STORAGE_BACKEND` | Factory | Yes (`"supabase"` or `"local"`) |
| `SUPABASE_URL` | SupabaseStorageAdapter | Yes (when backend = supabase) |
| `SUPABASE_SERVICE_ROLE` | SupabaseStorageAdapter | Yes (when backend = supabase) |
| `SUPABASE_BUCKET` | SupabaseStorageAdapter | Yes (default: `ticket-attachments`) |

### Signed URL TTL

- Default TTL: `settings.SIGNED_URL_TTL_SECONDS` (default 900 seconds / 15 min)
- Callers can override by passing a non-default `expires_seconds` value.

### Security

- `LocalStorageAdapter.delete()` validates that the resolved path stays within `media-dev/` (path traversal guard).
- Supabase service role key is loaded from environment and never logged.

### Retry & Backoff (Supabase)

`SupabaseStorageAdapter.upload()` implements retry with exponential backoff for transient failures:

| Attempt | Delay Before Retry |
|---------|-------------------|
| 1 | — (immediate) |
| 2 | 0.5 seconds |
| 3 | 1.0 seconds |
| Failure | Raises `StorageError` after 3rd attempt |

**Important distinctions:**
- `_validate_upload()` runs **before** the retry loop — `FileTooLargeError` and `DisallowedContentTypeError` are caller errors and are never retried.
- Only transient failures (network timeouts, 5xx responses) trigger retries.
- Each attempt uses the same pre-generated `object_key` (UUID + extension).
- Upload duration is logged at INFO level on success.
- Failed attempts are logged at WARNING level with the exception message.
- Final failure after all retries is logged at ERROR level.

`LocalStorageAdapter` does **not** implement retry — local filesystem writes are not subject to transient failures.

### Exceptions

| Exception | Parent | Meaning |
|---|---|---|
| `StorageError` | `Exception` | Base for all storage failures |
| `FileTooLargeError` | `StorageError` | Upload exceeds max bytes |
| `DisallowedContentTypeError` | `StorageError` | Content type not in allowlist |

---

## AiTriageAdapter (`tickets/adapters/ai_triage.py`)

### Protocol

```python
class AiTriageAdapter(Protocol):
    def analyze(self, input: AiTriageInput) -> AiTriageResult | None: ...
```

### Implementations

| Class | Behaviour | When used |
|---|---|---|
| `NoOpTriageAdapter` | Returns `None` | AI triage disabled (default), or enabled without a key |
| `OpenAiTriageAdapter` | Calls the OpenAI Chat Completions API with the prompt from `tickets/services/ai_triage_prompts.py`; validates the result against `CATEGORY_TREE` | `AI_TRIAGE_ENABLED` and `AI_TRIAGE_API_KEY` set |
| `MockTriageAdapter` | Returns a deterministic result | Tests |

Setting `AI_TRIAGE_API_KEY` in the environment turns `AI_TRIAGE_ENABLED` on (local and production
settings). `AI_TRIAGE_MODEL`, `AI_TRIAGE_TIMEOUT_SECONDS` and `AI_TRIAGE_MAX_DESCRIPTION_CHARS`
tune the call. Any API error or timeout returns `None`, so ticket creation never fails because of AI.

### Factory

```python
get_triage_adapter() -> AiTriageAdapter
```

Returns `OpenAiTriageAdapter` when `settings.AI_TRIAGE_ENABLED` is `True` and an API key is set;
otherwise `NoOpTriageAdapter` (with a warning if enabled without a key).

### DTOs

Input/output types live in `tickets/types/ai_triage_dto.py`:
- `AiTriageInput` — ticket ID, title, description, pathway, optional client_profile
- `AiTriageResult` — classification, follow-up questions, raw response, metadata
- `SuggestedClassification` — category, subcategory, urgency, confidence, reasoning
- `FollowUpQuestion` — question text and purpose

---

## NotificationsAdapter (`tickets/adapters/notifications.py`)

### Protocol

```python
class NotificationsAdapter(Protocol):
    def send(self, payload: NotificationPayload) -> None: ...
```

### Implementations

| Class | Behaviour | When used |
|---|---|---|
| `ConsoleNotificationsAdapter` | Logs `[NOTIFICATION] <event> <ref> → <recipients>` at INFO (to `logs/app.log`) | `EMAIL_HOST_PASSWORD` empty (development default) |
| `SendGridNotificationsAdapter` | Renders `templates/emails/<event>.html` + `.txt` with the brand context and sends through Django's `EMAIL_BACKEND` (SMTP in production; works with any SMTP provider) | `EMAIL_HOST_PASSWORD` set |

Recipients are resolved in `tickets/notification_dispatch.py` (an imperative-shell helper), not in
the adapter.

### Factory

```python
get_notifications_adapter() -> NotificationsAdapter
```

Returns `SendGridNotificationsAdapter` when `settings.EMAIL_HOST_PASSWORD` is set, otherwise
`ConsoleNotificationsAdapter`.

---

## Testing

Integration tests live in `tickets/tests/integration/test_adapters.py`:
- Protocol conformance via `isinstance()` checks
- `LocalStorageAdapter`: upload, delete, signed URL, cleanup, guardrails, path traversal rejection
- `NoOpTriageAdapter`: returns `None`
- `MockTriageAdapter`: returns deterministic `AiTriageResult`
- `ConsoleNotificationsAdapter`: logs without raising
- Factory function behaviour under different settings

`SupabaseStorageAdapter` and `OpenAiTriageAdapter` are covered only by factory-selection tests; nothing calls the live services in the test suite.
