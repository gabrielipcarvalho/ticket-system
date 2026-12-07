# Repository Layer — Architecture & Reference


---

## Overview

Repositories encapsulate all Django ORM access. They are the **only** modules that import from `tickets.models` or `django.db` (aside from models, migrations, admin, and test fixtures).

### The DTO Boundary Rule (Non-Negotiable)

1. Repos perform ORM operations internally.
2. ORM model instances are converted to Pydantic DTOs via `tickets/repos/mappers.py`.
3. Repos return **only** Pydantic DTOs to callers.
4. Nothing outside `tickets/repos/` may import from `django.db.models`.

### No Domain Logic in Repos

Repos do **not** compute urgency, enforce state transitions, validate pathways, or make any business decisions. They persist and retrieve data only. Pure service functions in `tickets/services/` handle all domain logic.

---

## Modules

### `tickets/repos/tickets_repo.py`

| Function | Signature | Returns | Notes |
|---|---|---|---|
| `create_ticket` | `(draft: TicketDraft, *, actor_id: UUID \| None) -> TicketDetail` | `TicketDetail` | Atomic: creates ticket + initial EventLog in one transaction |
| `get_ticket` | `(ticket_id: UUID) -> TicketDetail` | `TicketDetail` | Raises `NotFoundError` |
| `get_ticket_by_ref` | `(reference_number: int) -> TicketDetail` | `TicketDetail` | Raises `NotFoundError` |
| `list_tickets` | `(*, organization_id, requester_id, assignee_id, status, ordering, limit, offset) -> list[TicketDetail]` | `list[TicketDetail]` | Validated ordering allowlist |
| `update_ticket` | `(ticket_id: UUID, changes: dict) -> TicketDetail` | `TicketDetail` | Allowed-fields whitelist; raises `NotFoundError`, `ConflictError` |

**Ordering allowlist** (`ALLOWED_ORDERINGS`):
`created_at`, `-created_at`, `updated_at`, `-updated_at`, `reference_number`, `-reference_number`, `urgency`, `-urgency`, `status`, `-status`

Invalid orderings silently fall back to `-created_at` with a warning log.

### `tickets/repos/organizations_repo.py`

| Function | Signature | Returns |
|---|---|---|
| `get_organization` | `(org_id: UUID) -> OrganizationSummary` | `OrganizationSummary` |
| `get_organization_by_slug` | `(slug: str) -> OrganizationSummary` | `OrganizationSummary` |
| `list_organizations` | `(*, active_only: bool = True) -> list[OrganizationSummary]` | `list[OrganizationSummary]` |

### `tickets/repos/participants_repo.py`

| Function | Signature | Returns |
|---|---|---|
| `add_participant` | `(ticket_id, email, role, added_by_id, user_id) -> ParticipantInfo` | `ParticipantInfo` |
| `list_participants` | `(ticket_id: UUID) -> list[ParticipantInfo]` | `list[ParticipantInfo]` |
| `remove_participant` | `(participant_id: UUID) -> None` | `None` |

### `tickets/repos/attachments_repo.py`

| Function | Signature | Returns |
|---|---|---|
| `create_attachment` | `(ticket_id, uploaded_by_id, filename, content_type, supabase_key, size_bytes) -> AttachmentInfo` | `AttachmentInfo` |
| `list_attachments` | `(ticket_id: UUID) -> list[AttachmentInfo]` | `list[AttachmentInfo]` |
| `delete_attachment` | `(attachment_id: UUID) -> str` | Storage key (for adapter deletion) |

### `tickets/repos/eventlog_repo.py`

| Function | Signature | Returns |
|---|---|---|
| `log_event` | `(ticket_id, event: EventEntry, actor_id) -> EventLogDetail` | `EventLogDetail` |
| `list_events` | `(ticket_id: UUID) -> list[EventLogDetail]` | `list[EventLogDetail]` (chronological) |

---

## Mappers (`tickets/repos/mappers.py`)

Pure functions that convert ORM model instances to Pydantic DTOs:

| Function | Input Model | Output DTO |
|---|---|---|
| `ticket_to_dto` | `Ticket` | `TicketDetail` |
| `organization_to_dto` | `Organization` | `OrganizationSummary` |
| `participant_to_dto` | `TicketParticipant` | `ParticipantInfo` |
| `attachment_to_dto` | `Attachment` | `AttachmentInfo` |
| `eventlog_to_dto` | `EventLog` | `EventLogDetail` |

Mappers are internal to the repo layer. They should never be called from outside `tickets/repos/`.

---

## DTOs (`tickets/types/repo_dto.py`)

All read-side DTOs are frozen Pydantic `BaseModel` subclasses:

- `TicketDetail` — full ticket representation with all scalar fields
- `OrganizationSummary` — id, name, slug, tier, is_active
- `ParticipantInfo` — id, ticket_id, email, role, user_id, is_active, added_at
- `AttachmentInfo` — id, ticket_id, filename, content_type, supabase_key, size_bytes, created_at
- `EventLogDetail` — id, ticket_id, action, actor_id, old_value, new_value, metadata, created_at

---

## Exception Types (`tickets/repos/errors.py`)

| Exception | Parent | When raised |
|---|---|---|
| `RepoError` | `Exception` | Base class (not raised directly) |
| `NotFoundError` | `RepoError` | Entity lookup fails (`.get()` returns DoesNotExist) |
| `ConflictError` | `RepoError` | `IntegrityError` on create/update (duplicate, FK violation) |
| `WriteFailedError` | `RepoError` | `DatabaseError` on create (non-integrity DB failure) |

These exceptions abstract ORM errors so the service/view layer never catches Django-specific exceptions.

---

## Transaction Boundaries

- **`create_ticket()`**: Wrapped in `transaction.atomic()`. Creates the `Ticket` row and the initial `"created"` `EventLog` entry atomically. If either fails, both are rolled back.
- **`update_ticket()`**: Single `save(update_fields=...)` — no explicit transaction wrapper needed (single SQL UPDATE).
- All other repo functions are single-statement operations.

---

## Reference Number Generation (`ticket_reference_seq`)

- **Strategy**: Postgres SEQUENCE (`ticket_reference_seq`), created in migration `0002_ticket_reference_seq.py`.
- **Why**: `MAX(reference_number) + 1` is racy under concurrent inserts. SEQUENCE is atomic and lock-free.
- **Usage**: `_next_reference_number()` calls `SELECT nextval('ticket_reference_seq')` before inserting the row.
- **Safety net**: `Ticket.reference_number` has `unique=True` constraint as a backstop.
- **Rollback**: Migration reverse operation drops the sequence.

---

## Testing

Integration tests live in `tickets/tests/integration/test_repos.py`:
- CRUD operations for all 5 repos
- DTO type assertions (`isinstance()` checks)
- Exception handling (`NotFoundError`, `ConflictError`)
- Reference number uniqueness and monotonicity
- Update persistence (re-read from DB after update)
- Invalid ordering fallback
- EventLog chronological ordering
- Allowed-fields whitelist enforcement
