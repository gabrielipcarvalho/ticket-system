# Developer Workflow Guide

Day-to-day commands for working on the codebase. For first-time setup (database,
`.env.local`, first admin) follow the [README](../README.md) Quick start.

---

## Environment & Settings

| Environment | Settings module | Env file | Selected by |
|---|---|---|---|
| Local dev | `config.settings.local` | `.env.local` | `DJANGO_ENV` unset or `local` (default) |
| Production | `config.settings.production` | `.env` | `DJANGO_ENV=production` |
| Tests | `config.settings.test` | *(none — `TEST_DB_*` env vars)* | `pyproject.toml` → `[tool.pytest.ini_options]` |

`manage.py` and `config/wsgi.py` use `config.settings`, which picks local or production from
`DJANGO_ENV`. Every variable is listed in `.env.example` and in the README's
"Configuration reference".

---

## Running Tests

Tests need a local PostgreSQL server (see README → "Running tests").

```bash
# Full test suite
uv run python -m pytest

# Specific file / class
uv run python -m pytest tickets/tests/integration/test_repos.py -v
uv run python -m pytest tickets/tests/integration/test_repos.py::TestTicketsRepo -v
```

### Why `--reuse-db`?

`pyproject.toml` includes `addopts = "--reuse-db"`, so the test database survives between
runs and the suite starts faster. After changing models or migrations, run once with
`--create-db` to rebuild it.

### Test organisation

- `tickets/tests/test_*.py` — mostly pure unit tests (services, constants, template tags).
- `tickets/tests/integration/test_*.py` — DB-backed tests (`@pytest.mark.django_db`):
  repos, views, permissions, notifications, adapters.
- `accounts/tests/` — authentication and workspace sign-up.
- Shared fixtures live in `conftest.py` at the project root.

---

## Migrations

```bash
# Create a migration after model changes
uv run python manage.py makemigrations tickets accounts

# Apply migrations
uv run python manage.py migrate

# Check migration status / that nothing is missing
uv run python manage.py showmigrations tickets accounts
uv run python manage.py makemigrations --check --dry-run
```

After every `migrate`, a `post_migrate` signal (`tickets/signals.py`) enables Row Level
Security on all `public` tables (see README → "Database setup").

---

## Local Storage Mode

When `STORAGE_BACKEND=local` (the default in development):
- Files are stored in `<project root>/media-dev/` (git-ignored)
- Signed URLs are `file://` paths, so downloads only work on the same machine — this mode
  is for development and tests only
- No Supabase credentials needed
- The `cleanup()` helper method wipes the directory (used in tests)

When `STORAGE_BACKEND=supabase`:
- Files are uploaded to the configured Supabase Storage bucket
- `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` and `SUPABASE_BUCKET` must be set

---

## Frontend Development

The frontend uses Vite + Tailwind CSS v4 + HTMX + Alpine.js, integrated with Django via django-vite.

### Running the Dev Server

Two terminals are needed for local development:

```bash
# Terminal 1: Vite dev server (HMR, Tailwind compilation)
npm run dev

# Terminal 2: Django dev server
uv run python manage.py runserver
```

Vite serves assets on `localhost:5173`. Django's `django-vite` integration proxies to this in dev mode (`DJANGO_VITE["default"]["dev_mode"] = True`).

### NPM Commands

| Command | Purpose |
|---------|---------|
| `npm run dev` | Start Vite dev server (HMR on port 5173) |
| `npm run build` | Production build → `staticfiles/` (with `.vite/manifest.json`) |

### Production Build

Before deploying, build the frontend assets:

```bash
npm install && npm run build
```

This generates `staticfiles/.vite/manifest.json`, which django-vite reads when `dev_mode = False` (production settings). Run it as part of every deploy (see README → Deployment).

### File Structure

```
frontend/
├── main.js           # Entry point: fonts, HTMX, Alpine.js, particles
├── main.css          # Tailwind @theme tokens, animations
└── particles.js      # Constellation canvas (auth pages)
vite.config.js        # Vite config with @tailwindcss/vite plugin
package.json          # Dependencies and scripts
```

### Tailwind v4 Notes

This project uses **Tailwind CSS v4** with the `@tailwindcss/vite` plugin. There is **no** `tailwind.config.js` or `postcss.config.js` — configuration is done via the `@theme` directive in `frontend/main.css`. This is a deliberate choice, not a missing file.

---

## Architecture Guardrails

These rules are enforced by convention and verified in audit passes:

### 1. DTO Boundary
- Repos return **only** Pydantic DTOs — never ORM model instances.
- Read-side DTOs: `tickets/types/repo_dto.py`
- Service-layer DTOs: `tickets/types/dto.py`

### 2. ORM Isolation
- Only `tickets/repos/*.py` may import from `tickets.models` or `django.db`.
- Exceptions: `models.py` itself, `admin.py`, `migrations/`, test fixtures.

### 3. Pure Services
- `tickets/services/*.py` contain zero I/O, zero Django imports.
- They import only from `tickets/constants/` and `tickets/types/`.
- Pure functions: input DTOs in, output DTOs out.

### 4. Adapter Protocol Pattern
- All adapters define a `typing.Protocol` interface.
- Factory functions select concrete implementations via settings.
- No code outside `tickets/adapters/` imports concrete adapter classes.

### 5. No Domain Logic in Repos or Adapters
- No urgency computation, state transitions, or pathway validation in repos.
- Repos persist and retrieve — nothing more.

---

## Where to Add New Code

| What | Where |
|---|---|
| New ORM model | `tickets/models.py` |
| New repo function | `tickets/repos/<entity>_repo.py` |
| New repo DTO | `tickets/types/repo_dto.py` |
| New mapper | `tickets/repos/mappers.py` |
| New adapter | `tickets/adapters/<service>.py` (Protocol + impl + factory) |
| New pure service | `tickets/services/<name>.py` |
| New service DTO | `tickets/types/dto.py` |
| New constant/enum | `tickets/constants/<name>.py` |
| New integration test | `tickets/tests/integration/test_<name>.py` |
| New pure test | `tickets/tests/test_<name>.py` |

---

## Key URLs

| URL | Purpose |
|-----|---------|
| `/workspace/` | Workspace entry (enter org slug) |
| `/w/{slug}/` | Org hub (sign in / sign up) |
| `/w/{slug}/login/` | Workspace login |
| `/w/{slug}/signup/` | Workspace signup (auto-joins org) |
| `/accounts/login/` | Legacy login (redirects auth'd users to `/tickets/`) |
| `/accounts/logout/` | Logout (POST only) |
| `/tickets/` | Ticket list |
| `/tickets/service-line/` | Service line chooser (orgs in `SERVICE_LINE_ORG_SLUGS`) |
| `/tickets/new/` | Pathway select |
| `/tickets/new/<pathway>/` | Ticket intake form |
| `/tickets/success/<ref>/` | Submission confirmation |
| `/tickets/queue/` | Staff ticket queue (supports `?q=` text search) |
| `/tickets/detail/<ref>/` | Ticket detail |
| `/tickets/detail/<ref>/transition/` | Status transition (POST) |
| `/tickets/detail/<ref>/assign/` | Assign ticket (POST) |
| `/tickets/detail/<ref>/classify/` | Classify ticket (POST) |
| `/tickets/detail/<ref>/ai-accept/` | Accept AI triage (POST) |
| `/tickets/detail/<ref>/reanalyze/` | Re-run AI analysis (POST) |

---

## Seed Data

There is no seed data. `uv run python manage.py setup_portal` creates the operator
organization (first slug in `STAFF_ORG_SLUGS`) and a portal admin; client organizations are
added in the Django admin. Test fixtures in `conftest.py` create their own orgs: `org`
(Test Corp), `acme_org` (slug `acme`, a service-line org in test settings) and others.

---

## Common Gotchas

1. **Test DB reuse**: after changing migrations, run the suite once with `--create-db`.
2. **Missing env vars**: If Supabase adapter fails on init, check that `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` are set.
3. **Import order**: Always put `from __future__ import annotations` first if using `X | None` syntax in files that may be imported at class-definition time.
4. **Frozen DTOs**: All repo DTOs are `model_config = ConfigDict(frozen=True)`. Don't try to mutate them — create new instances instead.
5. **Admin vs Repo**: `admin.py` imports models directly (this is expected and permitted). It does not go through repos.
