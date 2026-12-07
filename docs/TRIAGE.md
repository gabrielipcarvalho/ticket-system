# Triage & Lifecycle Reference


---

## Ticket Lifecycle State Machine

```
             triage         start          resolve
  NEW ---------> TRIAGED ---------> IN_PROGRESS ---------> RESOLVED
   |               |                   |    |                 |
   | close         | close             |    | close           | close
   v               v                   |    v                 v
  CLOSED <---------- <-----------------    CLOSED            CLOSED
   |               back_to_triage           ^
   | reopen                                 |  reopen
   v                                        |
  NEW                                  IN_PROGRESS
```

### Transition Table

| Current Status | Action | New Status |
|---------------|--------|------------|
| `new` | `triage` | `triaged` |
| `new` | `close` | `closed` |
| `triaged` | `start` | `in_progress` |
| `triaged` | `close` | `closed` |
| `in_progress` | `resolve` | `resolved` |
| `in_progress` | `back_to_triage` | `triaged` |
| `in_progress` | `close` | `closed` |
| `resolved` | `close` | `closed` |
| `resolved` | `reopen` | `in_progress` |
| `closed` | `reopen` | `new` |

Transitions are validated by `tickets/services/transition.py`. Invalid transitions raise `InvalidTransitionError`.

---

## Staff Actions

All staff actions require `role` in `{staff, admin}`. End users receive 403.

| Action | Endpoint | Method | Description |
|--------|----------|--------|-------------|
| Transition | `/tickets/detail/<ref>/transition/` | POST | Execute a status transition (action in POST body) |
| Assign | `/tickets/detail/<ref>/assign/` | POST | Assign or unassign a staff member |
| Classify | `/tickets/detail/<ref>/classify/` | POST | Set category, subcategory (urgency auto-computed) |
| AI Accept | `/tickets/detail/<ref>/ai-accept/` | POST | Apply AI triage suggestions to the ticket |
| Re-analyze | `/tickets/detail/<ref>/reanalyze/` | POST | Re-run AI triage analysis |

---

## AI Triage Flow

### Configuration

| Setting | Purpose | Default |
|---------|---------|---------|
| `AI_TRIAGE_ENABLED` | Master switch | `False` |
| `AI_TRIAGE_API_KEY` | OpenAI API key | *(required when enabled)* |
| `AI_TRIAGE_MODEL` | Model name | `gpt-4o-mini` |

When `AI_TRIAGE_ENABLED=False` or no API key is set, the NoOp adapter is used (returns `None`).

### Automatic Analysis on Creation

Step 9 of the intake flow calls `get_triage_adapter().analyze()`. If a result is returned, it is stored in `ticket.ai_triage` (JSON field). Failures are logged and do not block ticket creation.

### Staff Re-analysis

Staff can trigger re-analysis from the AI triage panel. This calls the same adapter and overwrites the existing `ai_triage` data.

### Accept Flow

Staff click "Accept All Suggestions" to apply AI-suggested category, subcategory, and urgency. The classification is validated against `CATEGORY_TREE` before applying.

### Prompt Builder

`tickets/services/ai_triage_prompts.py` contains pure functions:
- `build_system_prompt()` -- includes all categories, urgency levels, output schema
- `build_user_message()` -- includes ticket title, description (truncated), pathway, org context
- `adjust_confidence()` -- heuristic post-processing of raw confidence scores

---

## Concurrency Safety

### Optimistic Locking

All staff action forms include a hidden `ticket_updated_at` field containing the ticket's `updated_at` timestamp (ISO 8601). On form submission:

1. The view parses `ticket_updated_at` from POST data
2. Passes `expected_updated_at` to `tickets_repo.update_ticket()`
3. The repo compares it with the DB value; if they differ, `StaleUpdateError` is raised
4. The view catches `StaleUpdateError` and shows: "This ticket was modified by another user. Please refresh and try again."

This is backward-compatible: when no timestamp is provided, the check is skipped.

---

## Search

The staff queue (`/tickets/queue/`) supports text search via the `?q=` query parameter.

- Searches `title` and `description` fields using `icontains` (case-insensitive substring)
- Pagination links preserve the search query
- Empty or missing `?q=` shows all tickets
- Search is staff-only (end users are redirected or receive 403)
