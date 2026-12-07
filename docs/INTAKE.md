# Ticket Intake Flow

## Overview

The ticket intake flow allows authenticated users to submit support tickets
through one of 3 pathways: Issue (Open a Ticket), Request (Services, IT / General service line only)
and Question. The Suggestion pathway is retired (`/tickets/new/suggestion/` returns 404); feature
ideas go to the suggestion board.

## Workspace-Based Login Flow

Users access the portal via `/workspace/` (or directly via `/w/{slug}/`). They enter their organization's workspace name (slug), which resolves to the organization hub at `/w/{slug}/`. From there they can sign in or create an account. Signing up via a workspace URL auto-joins the user to that organization; if the user's email domain matches one of the org's allowed domains, the account is activated immediately.

## Service Line Pre-Step

For users whose organization slug is listed in the `SERVICE_LINE_ORG_SLUGS` setting, the "New Ticket" flow inserts an extra step before pathway selection: the service line select page (`/tickets/service-line/`). It presents the service lines (Product Support and IT / General Support) as cards. The chosen `service_line` key is passed as a query parameter to the pathway select view, persisted into the ticket on creation, and determines which pathway cards are shown (IT / General shows Issue, Request and Question; Product Support shows Issue and Question). `it_general` is rejected server-side for orgs not in `SERVICE_LINE_ORG_SLUGS`.

## URL Routes

| URL | View | Method | Description |
|-----|------|--------|-------------|
| `/workspace/` | `workspace_entry_view` | GET/POST | Enter workspace slug |
| `/w/{slug}/` | `workspace_hub_view` | GET | Organization hub (sign in / sign up) |
| `/w/{slug}/login/` | `workspace_login_view` | GET/POST | Workspace login |
| `/w/{slug}/signup/` | `workspace_signup_view` | GET/POST | Workspace signup (auto-joins org) |
| `/tickets/` | `ticket_list_view` | GET | List user's tickets |
| `/tickets/service-line/` | `service_line_select_view` | GET | Service line chooser (`SERVICE_LINE_ORG_SLUGS` orgs) |
| `/tickets/new/` | `pathway_select_view` | GET | Choose ticket pathway |
| `/tickets/new/<pathway>/` | `ticket_intake_view` | GET/POST | Intake form |
| `/tickets/success/<ref>/` | `ticket_success_view` | GET | Confirmation page |
| `/tickets/queue/` | `staff_ticket_queue_view` | GET | Staff ticket queue (supports `?q=` search) |
| `/tickets/detail/<ref>/` | `ticket_detail_view` | GET | Ticket detail (staff + owner) |
| `/tickets/detail/<ref>/transition/` | `ticket_transition_view` | POST | Status transition |
| `/tickets/detail/<ref>/assign/` | `ticket_assign_view` | POST | Assign/unassign ticket |
| `/tickets/detail/<ref>/classify/` | `ticket_classify_view` | POST | Classify (category + urgency) |
| `/tickets/detail/<ref>/ai-accept/` | `ticket_ai_accept_view` | POST | Accept AI triage suggestions |
| `/tickets/detail/<ref>/reanalyze/` | `ticket_reanalyze_view` | POST | Re-run AI analysis |

## POST Flow (11 Steps)

1. **Pathway validation** — validate `pathway` against `Pathway` enum → 404 if invalid
2. **File pre-validation** — count, size, MIME type, magic bytes → re-render if invalid
3. **Form validation** — Django form (CSRF, field presence) → re-render if invalid
4. **DTO construction** — `CreateTicketInput` via Pydantic → map errors to form
5. **Service call** — `create_ticket(dto)` → `TicketDraft` (pure, no I/O)
6. **Repo persist** — `tickets_repo.create_ticket(draft, actor_id)` → `TicketDetail` + `EventLog`
7. **File upload** — per-file: `storage.upload()` → `attachments_repo.create_attachment()`
8. **Participants** — parse emails, deduplicate, `participants_repo.add_participant()`
9. **AI triage** — `get_triage_adapter().analyze()` → update ticket (OpenAI GPT-4o-mini when configured)
10. **Flash message** — `messages.success()` with TK-XXXXX reference
11. **Redirect** — to `/tickets/success/<ref>/`

## Attachment Rules

| Rule | Value | Setting |
|------|-------|---------|
| Max files per ticket | 10 | `MAX_ATTACHMENTS_PER_TICKET` |
| Max file size | 25 MB | `ATTACHMENTS_MAX_BYTES` |
| Allowed types | JPEG, PNG, GIF, WebP, MP4, MOV, WebM, AVI, PDF, TXT, CSV, ZIP, XLSX, DOCX | `ATTACHMENTS_ALLOWED_CONTENT_TYPES` |
| Magic byte validation | JPEG, PNG, GIF, WebP, PDF, ZIP, XLSX, DOCX | `_MAGIC_BYTES` in views.py |
| Storage backend | Supabase (prod) / Local filesystem (dev) | `STORAGE_BACKEND` |

Text and video types bypass magic byte validation (text has no reliable signature; video containers are not checked).

## Participant Handling

- Comma-separated emails in `participant_emails` field
- Validated with `django.core.validators.validate_email`
- Deduplicated (case-insensitive) via `set()`
- Capped at 50 entries per submission
- Invalid emails silently skipped (logged at DEBUG)
- `ConflictError` on duplicate (ticket, email) pair silently skipped

## Error Scenarios

| Error | Step | User Experience |
|-------|------|-----------------|
| Invalid pathway | 1 | 404 page |
| File too large / wrong type / too many | 2 | Form re-rendered with error, no ticket created |
| Magic byte mismatch | 2 | Form re-rendered with error, no ticket created |
| Empty title or short description | 3-4 | Form re-rendered with field error |
| Database write failure | 6 | Form re-rendered with generic error |
| File upload failure (StorageError) | 7 | Ticket created, warning toast shown, other files continue |
| AI triage failure | 9 | Ticket created normally, failure logged |

## Browser Compatibility

The file upload drop zone uses `new DataTransfer()` to sync the Alpine.js
file array with the hidden `<input>` element. This requires:

- Chrome 62+ (2017)
- Firefox 62+ (2018)
- Safari 14.1+ (2021)
- Edge 79+ (2020)

Older browsers will not correctly submit drag-dropped or removed files.

## Staff On-Behalf-Of Tickets

Staff users (`role="staff"` or `role="admin"`) can create tickets on behalf of client organizations.
The intake form shows an "Open on behalf of" dropdown (visible only to staff). The resulting ticket
is created with `requester=staff_user`, `organization=selected_org`, `opened_on_behalf=True`.

## Rate Limiting

`ticket_intake_view` is limited to 10 POSTs per hour per user (`django-ratelimit`). Other
write endpoints are limited per user, and login / sign-up / password-reset per IP. In
production the limits use the database cache (`manage.py createcachetable`).
