# ticket-system

A multi-organization support-ticket portal for teams that support several client
organizations at once. Clients sign in to their own workspace and open tickets; your staff
work a shared queue and kanban board, with SLA tracking, email notifications and optional AI
triage. Built with Django 5.2, HTMX, Alpine.js and Tailwind CSS. MIT licensed.

Everything that identifies a company, from the name and logo to the emails and copy, is
configuration. See [Branding your portal](#9-branding-your-portal).

---

## Contents

2. [Features](#2-features)
3. [How it works](#3-how-it-works), including [Using the portal](#using-the-portal) and the [user guide](docs/USER_GUIDE.md)
4. [Architecture](#4-architecture)
5. [Requirements](#5-requirements)
6. [Quick start (local development)](#6-quick-start-local-development)
7. [Database setup](#7-database-setup)
8. [File storage](#8-file-storage)
9. [Branding your portal](#9-branding-your-portal)
10. [Placeholders left in place](#10-placeholders-left-in-place)
11. [Configuration reference](#11-configuration-reference)
12. [Running tests](#12-running-tests)
13. [Deployment](#13-deployment)
14. [Management commands](#14-management-commands)
15. [Known issues and limitations](#15-known-issues-and-limitations)
16. [Contributing and license](#16-contributing-and-license)

---

## 2. Features

- **Three ticket types**: Open a Ticket (issue), Ask a Question, and Services (request, offered on
  the IT / General service line). All use one guided intake form (`tickets/constants/pathways.py`);
  feature ideas go to the suggestion board instead.
- **Two service lines**: Product Support for your software, and IT / General Support for
  clients who contract it.
- **Staff queue** across all organizations, with search, filters and pagination.
- **Kanban board** with configurable columns, swimlanes, filters and quick card actions.
- **Multiple assignees** per ticket (up to 5).
- **Labels, checklists and custom fields** that staff can manage.
- **Comments**: public replies, internal notes, on-behalf replies, @mentions, edit history
  and attachments.
- **Attachments**: up to 10 files per ticket, 25 MB each, with type and magic-byte validation.
- **SLA tracking** per urgency level (first response and resolution), with a
  `check_sla` command for cron.
- **Email notifications** for ticket events, plus one-click unsubscribe per ticket or for all
  notifications.
- **Suggestion board**: client admins post and vote on feature ideas, and staff respond on a timeline.
- **Reporting dashboard** for staff and for client org admins, with charts (including open-ticket
  age) and CSV export.
- **Optional AI triage** (OpenAI) that suggests a category, urgency and missing information.
- **Workspaces**: each organization gets `/w/<slug>/` with sign-in and sign-up, and email-domain
  auto-approval.
- **Security**: rate limiting on every write endpoint, security headers, superusers kept
  out of the portal, and Row Level Security auto-enabled on PostgreSQL.

---

## 3. How it works

### Organizations

```mermaid
flowchart LR
    subgraph Operator["Operator org (STAFF_ORG_SLUGS)"]
        S[Staff and admins]
    end
    subgraph Clients["Client organizations"]
        A[Acme: end users + org admins]
        G[Globex: end users + org admins]
    end
    A -- open tickets --> Q[(Shared ticket queue)]
    G -- open tickets --> Q
    S -- triage / work / resolve --> Q
```

- **Operator organization**: your own support team. Its slug is the first entry of
  `STAFF_ORG_SLUGS` (default `support`), and `manage.py setup_portal` creates it. Tickets
  raised *by* the operator org are "operator-internal" and get a two-sided discussion
  timeline.
- **Client organizations**: everyone you support. Each has a **tier**
  (`tickets/constants/organization_tiers.py`). The tier is a label that staff see next to the
  organization on every ticket; it doesn't change what the organization can do:

  | Tier | Meaning |
  |---|---|
  | `client` | Paying client with a contract |
  | `prospect` | In the sales pipeline (default for new orgs) |
  | `demo` | Trial / demo user |
  | `individual` | A person not tied to an organization |

  Organizations also hold `allowed_email_domains` and an optional `client_profile` (free text
  passed to AI triage for scope checks). Whether an organization can raise IT / General
  tickets is set by `SERVICE_LINE_ORG_SLUGS` (see "Service lines" below).

### Roles

Defined in `accounts/constants/roles.py`:

| Role | Who | Can do |
|---|---|---|
| `end_user` | Client staff | Open tickets, comment, and see their own tickets (and tickets they are CC'd on) |
| `end_user` + **org admin** (`is_org_admin`) | Client team leads | All of the above, plus every ticket in their organization, the org dashboard and the suggestion board |
| `staff` | Your support team | The queue, kanban, triage, assignment, internal notes, labels, custom fields, dashboard, user approval, and opening tickets on behalf of clients |
| `admin` | Your support leads | Everything staff can do, plus reclassifying already-categorized tickets and removing other participants |

> **Superusers are not portal users.** Accounts created with `createsuperuser` can only use
> the Django admin at `/admin/`. A middleware redirects them away from every portal page.
> This keeps the all-powerful account away from day-to-day use. So you will normally have
> **two** accounts: a superuser for `/admin/` (to manage organizations) and a portal
> **admin** (created by `setup_portal`) for the support work itself.

### Workspaces and sign-up

1. A user visits `/workspace/`, types their organization's slug and lands on `/w/<slug>/`.
2. They sign up there and automatically join that organization.
3. If their email domain is in the organization's `allowed_email_domains`, the account is
   **active immediately**. Otherwise it is **pending** until staff approve it at
   `/staff/pending/`.
4. Someone who signs up to an **operator** org (`STAFF_ORG_SLUGS`) from a trusted domain becomes
   `staff`. Everyone else becomes `end_user`. Staff can change roles and org-admin
   status at `/staff/users/`.

`/accounts/login/` signs in any user. `/w/<slug>/login/` only accepts members of that
workspace.

### Service lines

Organizations listed in `SERVICE_LINE_ORG_SLUGS` see an extra step when they open a
ticket (`/tickets/service-line/`): **Product Support** (Issue, Question) or **IT /
General Support** (Issue, Request, Question). Every other organization goes straight to
the pathway picker. The server rejects `it_general` for organizations not in that list.

### Ticket lifecycle

Statuses and transitions are in `tickets/constants/status.py`:

```text
new ──triage──▶ triaged ("Reviewed") ──start──▶ in_progress ──resolve──▶ resolved
 │                 │                          ◀──back_to_triage──┘   │
 └─────cancel──────┴──────────cancel──────────────────────────▶ resolved (cancelled)
                                         in_progress ◀──reopen──────┘
```

- Staff **classify** a ticket (category, subcategory, urgency). Choosing **Auto-compute** sets
  **urgency** (`low`, `medium`, `high`, `critical`) to the lowest level in the subcategory's
  urgency range. Classifying a `new` ticket moves it to `triaged` (shown as "Reviewed").
- Adding an assignee to a `triaged` ticket moves it to `in_progress` automatically.
- **SLA targets** (`tickets/constants/sla.py`): first response / resolution of
  1 h / 8 h (critical), 4 h / 24 h (high), 12 h / 48 h (medium) and 24 h / 72 h (low). A ticket
  is "at risk" once 80% of its window has passed.

### Notifications

Sending is fire-and-forget, so an email failure never blocks the request.

| Event | Recipients |
|---|---|
| Ticket created | Staff inbox (`STAFF_NOTIFICATION_EMAIL`), the requester, and the triage list (`TRIAGE_NOTIFICATION_EMAILS`) |
| Ticket opened on behalf of a client | That organization's org admins |
| Assigned | Staff inbox and the newly added assignee |
| Status changed / resolved | Staff inbox, the requester, active CC participants and all assignees |
| Reopened | Triage list |
| Public comment | Requester, assignees, CC participants and @mentioned users (not the author) |
| Internal note | Staff CC/BCC participants and @mentioned staff only |
| Suggestion posted | Staff inbox |
| Suggestion status changed | The suggestion's author, voters and commenters (not the person who changed it) |
| Suggestion comment | The suggestion's author and earlier commenters (not the comment's author) |

Every email has an unsubscribe link (per ticket, or all notifications). The link opens a
confirmation page and nothing changes until the user clicks the button. This stops
email security scanners, which follow every link, from unsubscribing people.
The staff inbox and the triage list are operational and are never unsubscribed.

### Using the portal

The **[user guide](docs/USER_GUIDE.md)** walks through every screen, step by step, for each kind of user:

- **Clients**: signing up, opening a ticket (every form field), following it, comments, @mentions,
  CC, cancelling, emails and unsubscribing.
- **Organization admins**: all organization tickets, the dashboard and CSV export, team management,
  and the suggestion board.
- **Staff**: the queue, working a ticket from New to Resolved, comment types and who sees them, AI
  triage, opening tickets on behalf of clients, SLA rules, the kanban board, and rate limits.
- **Administrators**: approving sign-ups, managing users, labels, custom fields, reports, the Django
  admin, and the SLA job.

It ends with a list of current known issues.

---

## 4. Architecture

The code follows **functional core / imperative shell**:

```text
config/            Django project: settings/, urls.py, branding.py, health check
accounts/          Custom User (email login, UUID ids), auth views, roles, middleware
tickets/
  constants/       Enums and lookup tables (statuses, categories, SLA, tiers)
  types/           Pydantic DTOs passed between layers
  services/        PURE functions: no Django imports, no I/O, DTOs in, DTOs out
  repos/           The ONLY place the ORM is used; returns DTOs via mappers.py
  adapters/        External I/O behind Protocols: storage, email, AI triage
  views*.py        Thin shell: parse, validate, service, repo, adapter, respond
  management/      setup_portal, check_sla
templates/         Django templates (HTMX partials in templates/partials/)
frontend/          Vite entry (main.js), Tailwind v4 theme (main.css)
```

Rules the codebase keeps (and the tests check some of them):

- Services never import Django or touch the database. Repos never hold business rules.
- Adapters are chosen by settings (`STORAGE_BACKEND`, whether an AI key is set,
  `EMAIL_BACKEND`), so you can swap a provider by adding an adapter that implements the
  Protocol.
- Imports go at the top of each file, apart from a few deliberate lazy imports (optional SDKs such as
  `openai` and `supabase`, and circular-import breaks). Logging uses `logging`, never `print()`.

Further reading: `docs/USER_GUIDE.md` (using the portal), `docs/ADAPTERS.md`, `docs/REPOS.md`, `docs/TRIAGE.md`, `docs/INTAKE.md`,
`docs/DEV-WORKFLOW.md`.

---

## 5. Requirements

- **Python 3.12** and [**uv**](https://docs.astral.sh/uv/) (dependency manager; it can
  install Python for you)
- **Node.js 20** (see `.nvmrc`) and npm, for the Vite / Tailwind frontend
- **PostgreSQL 14 or newer**: local, Docker, Supabase or any managed Postgres

**SQLite is not supported.** The code and the test suite rely on PostgreSQL behaviour.

---

## 6. Quick start (local development)

Each step assumes you are in the project folder.

**1. Get the code and install dependencies**

```bash
git clone https://github.com/gabrielipcarvalho/ticket-system.git
cd ticket-system
uv sync
npm install
```

**2. Create a database.** Follow [§7 Database setup](#7-database-setup) (about 2 minutes
with Option A). You need a database name, user and password.

**3. Create your env file**

```bash
cp .env.example .env.local
```

Open `.env.local` and set at least:

- `SECRET_KEY`: any long random string. Generate one with
  `uv run python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"`
- `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`: the values from step 2. The
  defaults in `.env.example` match Option A.

Everything else can stay as it is. Branding defaults to the placeholders, storage is
`local` and emails are printed to the terminal.

**4. Create the tables**

```bash
uv run python manage.py migrate
```

**5. Create your operator organization and first portal admin**

```bash
uv run python manage.py setup_portal --email admin@example.com --domain example.com
```

It asks for a password. Use your real email and domain. `--domain` means people who sign
up with that domain on your operator workspace become staff automatically.

Optionally, create a superuser for the Django admin (`/admin/`), which is where you add client
organizations:

```bash
uv run python manage.py createsuperuser
```

**6. Run the app.** Use two terminals.

```bash
# Terminal 1: Vite dev server (CSS/JS with hot reload) on http://localhost:5173
npm run dev
```

```bash
# Terminal 2: Django on http://localhost:8000
uv run python manage.py runserver
```

**7. Sign in.** Open <http://localhost:8000/>, the landing page. Sign in at
<http://localhost:8000/accounts/login/> with the portal admin from step 5. Staff and admins land on
the ticket queue (`/tickets/queue/`). Client users land on their ticket list (`/tickets/`). Password-reset emails appear in terminal 2.
Ticket notifications are emailed only when `EMAIL_HOST_PASSWORD` is set. Until then, each one is
written to `logs/app.log` as a `[NOTIFICATION]` line, so you can see who would have been emailed.

---

## 7. Database setup

You need to create the database yourself. Migrations create all the tables, and there is
no seed data.

### Option A: local PostgreSQL

Install and start PostgreSQL:

```bash
# macOS (Homebrew)
brew install postgresql@16
brew services start postgresql@16

# Ubuntu / Debian
sudo apt install postgresql
sudo systemctl start postgresql

# Docker (any OS). Creates the user and database below for you, so you can skip the psql step.
docker run --name ticket-system-db -e POSTGRES_USER=ticket_system -e POSTGRES_PASSWORD=change-me \
  -e POSTGRES_DB=ticket_system -p 5432:5432 -d postgres:16
```

Create a user (with `CREATEDB`, which the test suite needs) and a database:

```bash
# macOS (Homebrew): your OS user is already a Postgres superuser
psql -h localhost -d postgres -c "CREATE ROLE ticket_system WITH LOGIN PASSWORD 'change-me' CREATEDB;"
psql -h localhost -d postgres -c "CREATE DATABASE ticket_system OWNER ticket_system;"

# Ubuntu / Debian: run the same two commands as the postgres OS user
sudo -u postgres psql -c "CREATE ROLE ticket_system WITH LOGIN PASSWORD 'change-me' CREATEDB;"
sudo -u postgres psql -c "CREATE DATABASE ticket_system OWNER ticket_system;"
```

These match the defaults in `.env.example` (`DB_NAME=ticket_system`,
`DB_USER=ticket_system`, `DB_PASSWORD=change-me`, `DB_HOST=localhost`, `DB_PORT=5432`). Use
a real password for anything beyond your laptop.

### Option B: Supabase

1. Create a project at [supabase.com](https://supabase.com) and note the database password.
2. Open **Connect** (or **Project Settings → Database**) and copy the **Session pooler**
   connection parameters. They work over IPv4. The *direct* connection may need IPv6.
3. Fill `.env.local` (or `.env` in production) from them, for example:

   ```dotenv
   DB_NAME=postgres
   DB_USER=postgres.<project-ref>
   DB_PASSWORD=<your database password>
   DB_HOST=aws-0-<region>.pooler.supabase.com
   DB_PORT=5432
   ```

4. Run `uv run python manage.py migrate` as usual.

**Row Level Security.** Supabase publishes everything in the `public` schema through its
auto-generated REST API (PostgREST). Anyone with your project's anon key could otherwise read
or write those tables. After every `migrate`, a `post_migrate` signal (`tickets/signals.py`)
turns on **Row Level Security with no policies** for every `public` table that lacks it. That
blocks all access through the API. Django connects as the table owner, so the app keeps
full access. On a plain PostgreSQL server the step is harmless.

### After migrating

- **Production only:** run `uv run python manage.py createcachetable` once. Production
  uses the database cache, which the rate limiter needs to share counts across workers.
  Development uses the in-memory cache.
- **No seed data.** `setup_portal` (see [§14](#14-management-commands)) creates the operator
  organization and a portal admin. Add **client organizations** in the Django admin:
  sign in at `/admin/` as a superuser, open **Organizations → Add**, and set:
  - **Name** and **Slug**. The slug is the workspace address, `/w/<slug>/`.
  - **Tier**: `client`, `prospect`, `demo` or `individual`. It's a label for your staff only.
  - **Allowed email domains**: a JSON list such as `["acme.example.org"]`. Users from these
    domains are approved automatically on sign-up.
  - Optionally a **Client profile** (context for AI triage).
- If the organization should choose between Product and IT / General support, add its slug to
  `SERVICE_LINE_ORG_SLUGS` and restart the app.
- Then send the client their workspace link: `https://<your host>/w/<slug>/`.

### Test database

Tests use `config.settings.test`, which reads `TEST_DB_*` variables (not `.env.local`).
Django creates and manages a separate `test_<TEST_DB_NAME>` database, so the role needs
`CREATEDB`. See [§12](#12-running-tests).

---

## 8. File storage

Attachments (ticket, comment and suggestion files) go through a storage adapter chosen by
`STORAGE_BACKEND`:

| Value | Where files go | Use for |
|---|---|---|
| `local` (default in development) | `<project>/media-dev/` (git-ignored); download links are `file://` paths | Development and tests only, because downloads only work on the same machine |
| `supabase` (default in production) | A **private** Supabase Storage bucket; downloads use signed URLs valid for 15 minutes | Production |

To set up Supabase Storage:

1. In your Supabase project, go to **Storage → New bucket**, name it `ticket-attachments` (or
   set `SUPABASE_BUCKET`) and leave **Public bucket** off.
2. Set `SUPABASE_URL` (`https://<project-ref>.supabase.co`) and `SUPABASE_SERVICE_ROLE_KEY`
   (**Project Settings → API → service_role**). The service-role key is a server-side
   secret. Never expose it to browsers or commit it.

Limits (`config/settings/base.py`): 10 attachments per ticket
(`MAX_ATTACHMENTS_PER_TICKET`), 25 MB per file (`ATTACHMENTS_MAX_BYTES`), and the content types
in `ATTACHMENTS_ALLOWED_CONTENT_TYPES` (images, common videos, PDF, text, CSV, ZIP,
XLSX, DOCX). Image, PDF and Office files must also pass a magic-byte check.

Organization logo uploads (Django admin) are stored under `MEDIA_ROOT`, but the portal doesn't display them yet.

---

## 9. Branding your portal

Every brand value is an environment variable, so you never need to edit code to rebrand.

### 9.1 Names, tagline and contact address

Set these in `.env.local` (development) or `.env` (production) and restart:

| Variable | Default (placeholder) | Where it appears |
|---|---|---|
| `BRAND_SITE_NAME` | `Support Portal` | Browser titles, header logo alt text, every email header and footer, landing page |
| `BRAND_COMPANY_NAME` | `Example Co` | Portal footer and copyright, landing page, operator org name created by `setup_portal` |
| `BRAND_PRODUCT_NAME` | `Example App` | The software you support: landing page copy and the service-line picker |
| `BRAND_TAGLINE` | `Fast, friendly support for your team.` | Landing page title |
| `BRAND_SUPPORT_EMAIL` | `support@example.com` | Landing page footer contact link |
| `BRAND_LOGO_PATH` | `img/brand-logo.svg` | Portal header and landing page logo |
| `BRAND_FAVICON_PATH` | `img/brand-logo.svg` | Browser tab icon |

Templates read these as `{{ brand.site_name }}` and so on. The values come from
`config/branding.py` through the `tickets.context_processors.branding` context processor,
and the same function adds them to every email.

Also set the email sender: `DEFAULT_FROM_EMAIL=Acme Help <noreply@help.example.com>`.

### 9.2 Logo and favicon

1. Put your files in `tickets/static/img/`, for example `tickets/static/img/my-logo.svg`.
   An SVG or a PNG about 64 px tall works well in the header, which shows it at 32 px.
2. Point the settings at them (paths are relative to the static folder):
   `BRAND_LOGO_PATH=img/my-logo.svg` and `BRAND_FAVICON_PATH=img/my-favicon.svg`.
3. In production, run `collectstatic` again (see [§13](#13-deployment)).

The shipped `tickets/static/img/brand-logo.svg` is a neutral placeholder. Replace it or point
away from it.

### 9.3 Colours and fonts

The theme uses Tailwind CSS v4. There is no `tailwind.config.js`. Colours, fonts and
animations are defined with the `@theme` directive in `frontend/main.css`, and the templates
use Tailwind utility classes (the default accents are `violet` and `blue`). Fonts are
self-hosted through `@fontsource-variable/*` packages imported in `frontend/main.js`.
`npm run dev` shows your changes live. Run `npm run build` before deploying.

### 9.4 Landing page

`templates/landing.html` is the public home page at `/`. Names, tagline, logo and contact
already come from `brand.*`. Edit the marketing copy, the sample "trusted by" names
(Acme Corp, Globex, Initech, Northwind) and the mock screenshots by hand.

### 9.5 Emails

`templates/emails/` holds an `.html` and a `.txt` version of every email. All of them extend
`_base_email.html` / `_base_email.txt`, which print `brand.site_name`. Edit those two
files to change the shared header and footer.

### 9.6 What clients can ask for

- **Ticket categories and subcategories**: `tickets/constants/categories.py`
  (`CATEGORY_TREE`). The `product` track is your software, and the `it_general` track covers
  General IT work.
- **Pathways** (Issue, Request, Question): `tickets/constants/pathways.py`. Their card titles and
  descriptions are in `PATHWAY_META` in `tickets/views.py`.
- **Service-line labels**: `tickets/constants/service_lines.py`.
- **AI triage wording**: `tickets/services/ai_triage_prompts.py`.

The category keys (`product_bug`, `it_*` …) are stored on tickets. Change labels freely, but
keep existing keys once you have real tickets.

### 9.7 Per-organization logos

The Django admin accepts a logo per organization, but no page shows it yet; the portal always uses
`BRAND_LOGO_PATH`.

---

## 10. Placeholders left in place

These ship with the repo and should be replaced before you go live:

| Placeholder | Where | Replace with |
|---|---|---|
| `Support Portal` | `BRAND_SITE_NAME` | Your portal's name |
| `Example Co` | `BRAND_COMPANY_NAME` | Your company name |
| `Example App` | `BRAND_PRODUCT_NAME` | The product you support |
| `Fast, friendly support for your team.` | `BRAND_TAGLINE` | Your tagline |
| `support@example.com` | `BRAND_SUPPORT_EMAIL` | Your public support address |
| `img/brand-logo.svg` (neutral placeholder mark) | `BRAND_LOGO_PATH`, `BRAND_FAVICON_PATH`, `tickets/static/img/brand-logo.svg` | Your logo / favicon |
| `Support Portal <noreply@example.com>` | `DEFAULT_FROM_EMAIL` | A sender on a domain you have verified with your email provider |
| `tickets@example.com` | `STAFF_NOTIFICATION_EMAIL` | Your team's shared inbox |
| *(empty)* | `TRIAGE_NOTIFICATION_EMAILS`, `STACKTRACE_ALLOWED_EMAILS` | The people who should get triage alerts / see developer stacktrace comments |
| `support` | `STAFF_ORG_SLUGS` | Your operator org slug (also your staff workspace: `/w/support/`) |
| *(empty)* | `SERVICE_LINE_ORG_SLUGS` | Slugs of clients who choose Product vs IT / General |
| `smtp.example.com` | `EMAIL_HOST` (+ `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`) | Your SMTP provider |
| `change-me-to-a-long-random-string` | `SECRET_KEY` | A long random secret |
| `ticket_system` / `change-me` | `DB_*` | Your database credentials |
| `https://your-project-ref.supabase.co`, `your-service-role-key` | `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` | Your Supabase project (production storage) |
| Acme Corp, Globex, Initech, Northwind; mock tickets | `templates/landing.html` | Your own landing copy |
| `https://example.com/` link in the landing footer | `templates/landing.html` | Your company website |

### Before going live

- [ ] `DJANGO_ENV=production` in the process environment, and a strong `SECRET_KEY` in `.env`
- [ ] `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` and `SITE_URL` set to your real domain
- [ ] SMTP configured, and your sender domain verified (SPF / DKIM) with your provider
- [ ] All `BRAND_*` values set, with your logo and favicon in place
- [ ] `STAFF_ORG_SLUGS` matches your operator org, `setup_portal` run, superuser created
- [ ] `STORAGE_BACKEND=supabase` with a **private** bucket
- [ ] `createcachetable` run, `check_sla` cron installed
- [ ] HTTPS working, then raise `SECURE_HSTS_SECONDS` from 3600 to 31536000 once stable
- [ ] Database backups scheduled

---

## 11. Configuration reference

All variables also appear, with comments, in `.env.example`. Development reads
`.env.local` and production reads `.env`.

**Settings selection** (must be in the real process environment, not in an env file):

| Variable | Default | Description |
|---|---|---|
| `DJANGO_ENV` | `local` | `local` → `config.settings.local`, `production` → `config.settings.production`. Read by `config/settings/__init__.py` before any env file loads. `gunicorn.conf.py` sets it to `production` for the workers. |

**Django and hosting**

| Variable | Default | Required | Description |
|---|---|---|---|
| `SECRET_KEY` | — | Yes (production refuses to start without it) | Django secret key |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` (dev), empty (prod) | Production | Comma-separated host names |
| `SITE_URL` | `http://localhost:8000` | Production | Base URL used in email links |
| `CSRF_TRUSTED_ORIGINS` | empty | Production | Comma-separated origins, e.g. `https://support.example.com` |
| `MEDIA_ROOT` | `<project>/media` | No | Where organization logo uploads are stored |
| `SECURE_HSTS_SECONDS` | `3600` | No | HSTS max-age (production only) |
| `GUNICORN_LOG_LEVEL` | `info` | No | Gunicorn log level |

**Database**

| Variable | Default | Required | Description |
|---|---|---|---|
| `DB_NAME`, `DB_USER`, `DB_PASSWORD` | — | Yes | PostgreSQL credentials |
| `DB_HOST`, `DB_PORT` | `localhost`, `5432` | Yes in production | PostgreSQL host and port |
| `TEST_DB_NAME` | `ticket_system_test` | Tests | Base name; Django creates `test_<name>` |
| `TEST_DB_USER` | `postgres` | Tests | Role with `CREATEDB` |
| `TEST_DB_PASSWORD`, `TEST_DB_HOST`, `TEST_DB_PORT` | empty, `localhost`, `5432` | Tests | |

**Storage**

| Variable | Default | Required | Description |
|---|---|---|---|
| `STORAGE_BACKEND` | `local` (dev), `supabase` (prod) | No | `local` or `supabase` |
| `SUPABASE_URL` | empty | With `supabase` | `https://<project-ref>.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | empty | With `supabase` | Server-side secret |
| `SUPABASE_BUCKET` | `ticket-attachments` | No | Private bucket name |

**Email and notifications**

| Variable | Default | Required | Description |
|---|---|---|---|
| `DEFAULT_FROM_EMAIL` | `<BRAND_SITE_NAME> <noreply@example.com>` | Production | Sender of every email |
| `STAFF_NOTIFICATION_EMAIL` | `tickets@example.com` | No | Shared staff inbox |
| `TRIAGE_NOTIFICATION_EMAILS` | empty | No | Comma-separated. Alerted on new and reopened tickets |
| `STACKTRACE_ALLOWED_EMAILS` | empty | No | Comma-separated. Who can see the developer-only "stacktrace" comment channel |
| `EMAIL_HOST` | `smtp.example.com` | Production | SMTP host (development prints emails to the console) |
| `EMAIL_PORT` | `587` | No | |
| `EMAIL_USE_TLS` | `true` | No | |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | empty | Production | SMTP credentials. For SendGrid: `apikey` and your API key. **Ticket notifications are only emailed when `EMAIL_HOST_PASSWORD` is set**; without it they are only logged to `logs/app.log` (password-reset emails still use `EMAIL_BACKEND`) |

**Branding**: see [§9.1](#91-names-tagline-and-contact-address) (`BRAND_SITE_NAME`,
`BRAND_COMPANY_NAME`, `BRAND_PRODUCT_NAME`, `BRAND_TAGLINE`, `BRAND_SUPPORT_EMAIL`,
`BRAND_LOGO_PATH`, `BRAND_FAVICON_PATH`).

**Organizations**

| Variable | Default | Description |
|---|---|---|
| `STAFF_ORG_SLUGS` | `support` | Comma-separated operator org slugs. The first one is created by `setup_portal` |
| `SERVICE_LINE_ORG_SLUGS` | empty | Comma-separated client org slugs that choose a service line |

**AI triage (optional)**

| Variable | Default | Description |
|---|---|---|
| `AI_TRIAGE_API_KEY` | empty | An **OpenAI** API key. Setting it turns AI triage on. |
| `AI_TRIAGE_MODEL` | `gpt-4o-mini-2024-07-18` | OpenAI model used for triage |

Other tunables (attachment limits, `TIME_ZONE`, which defaults to UTC) live
in `config/settings/base.py`.

---

## 12. Running tests

The suite has about 1,400 tests and takes around two minutes against a local PostgreSQL server.
It never uses `.env.local`. Point it at a role that has `CREATEDB`, such as the one from
[§7 Option A](#option-a-local-postgresql):

```bash
TEST_DB_USER=ticket_system TEST_DB_PASSWORD=change-me uv run pytest
```

- Django creates `test_ticket_system_test` on the first run. `--reuse-db` (set in
  `pyproject.toml`) keeps it between runs. After changing migrations, add `--create-db`.
- Run one file: `uv run pytest tickets/tests/integration/test_views.py -v`.
- CI (`.github/workflows/ci.yml`) runs `manage.py check`, `makemigrations --check` and the full
  suite against a `postgres:16` service container on every push and pull request.

---

## 13. Deployment

Any Linux host that runs Python and a reverse proxy works. The outline below uses Gunicorn
behind nginx.

```bash
# On the server, in the project folder
export DJANGO_ENV=production         # also put this in your service definition
cp .env.example .env                 # then fill in production values (see §10 checklist)
uv sync --no-dev
npm ci && npm run build              # builds CSS/JS into ./staticfiles (do this BEFORE collectstatic)
uv run python manage.py collectstatic --noinput
uv run python manage.py migrate
uv run python manage.py createcachetable
uv run python manage.py setup_portal --email you@help.example.com --domain help.example.com   # your real email + domain
uv run gunicorn -c gunicorn.conf.py  # serves config.wsgi:application on 127.0.0.1:8001
```

`gunicorn.conf.py` binds to `127.0.0.1:8001`, runs 2 workers, writes logs to
`logs/gunicorn_*.log` and stays in the foreground, so let a process manager supervise it. A
minimal systemd unit:

```ini
[Unit]
Description=ticket-system
After=network.target

[Service]
WorkingDirectory=/srv/ticket-system
Environment=DJANGO_ENV=production
ExecStart=/usr/local/bin/uv run gunicorn -c gunicorn.conf.py
Restart=on-failure
User=www-data

[Install]
WantedBy=multi-user.target
```

nginx (HTTPS via your certificate tool of choice):

```nginx
server {
    listen 443 ssl;
    server_name support.example.com;

    client_max_body_size 30m;            # attachments are up to 25 MB

    location /static/ { alias /srv/ticket-system/staticfiles/; }
    location /media/  { alias /srv/ticket-system/media/; }

    location / {
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;   # required: Django trusts this for HTTPS
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

**SLA check cron.** `check_sla` logs breached and at-risk tickets. It doesn't send emails.
Every 15 minutes is a sensible interval:

```cron
*/15 * * * * cd /srv/ticket-system && DJANGO_ENV=production /usr/local/bin/uv run python manage.py check_sla >> logs/check_sla.log 2>&1
```

**Other notes**

- Application logs go to `logs/app.log` and `logs/ai_triage.log` (the folder is created
  automatically).
- `GET /health/` returns `{"status": "ok"}` when the database is reachable, which is useful for
  uptime monitors and load balancers.
- Production forces HTTPS (`SECURE_SSL_REDIRECT`), secure cookies, `X-Frame-Options: DENY`
  and HSTS, which starts at 1 hour. Raise `SECURE_HSTS_SECONDS` once everything works over
  HTTPS.

---

## 14. Management commands

| Command | Purpose |
|---|---|
| `setup_portal` | Create the operator organization and a portal admin. Safe to re-run. |
| `check_sla` | Log breached and at-risk tickets (run from cron). |
| `createsuperuser` | Django admin account for `/admin/` (organizations, raw data). Cannot use the portal. |
| `migrate`, `createcachetable`, `collectstatic` | Standard Django setup (see §7 and §13). |

`setup_portal` options:

| Option | Default | Description |
|---|---|---|
| `--email` | (required) | Portal admin email. If the user exists, they are promoted to admin in the operator org |
| `--password` | prompt | Password for a new admin. Existing users keep theirs unless you pass one |
| `--first-name`, `--last-name` | `Portal`, `Admin` | Name for a new admin |
| `--org-name` | `BRAND_COMPANY_NAME` | Display name if the operator org is created |
| `--domain` | none | Repeatable. Adds a domain to the operator org's `allowed_email_domains`, so people who sign up with it become staff |
| `--no-input` | off | Never prompt. A new admin then needs `--password` |

All commands run as `uv run python manage.py <command>`.

---

## 15. Known issues and limitations

- **No Content-Security-Policy header.** Alpine.js needs `unsafe-eval` and Vite injects
  inline scripts. The other security headers are set.
- **The staff queue is global**: staff see tickets from every organization. Organizations
  are isolated from *each other*, not from your staff.
- **Organizations are managed in the Django admin only.** There is no portal screen for
  creating them.
- **Local storage is development-only.** Its download links are `file://` paths.
- **AI triage supports OpenAI only.** Other providers need a new adapter in
  `tickets/adapters/ai_triage.py`.
- **`check_sla` only logs.** It doesn't send escalation emails.
- **Product gaps** found while writing the user guide, such as checkbox custom fields and the
  hidden kanban WIP limits, are listed in
  [docs/USER_GUIDE.md → Known issues](docs/USER_GUIDE.md#known-issues).
- **Notification emails need SMTP authentication.** The notifications adapter sends only when
  `EMAIL_HOST_PASSWORD` is set, so an unauthenticated SMTP relay won't send them.
- English only. The time zone is UTC (`TIME_ZONE` in `config/settings/base.py`).
- **One test can be flaky.** The rate-limit tests use fixed one-minute windows, so very rarely
  a test whose requests straddle a minute boundary sees a 200 instead of a 429. Rerun it.

---

## 16. Contributing and license

Issues and pull requests are welcome. Please keep the architecture rules in [§4](#4-architecture)
(pure services, ORM only in repos) and add tests. `uv run pytest`, `manage.py check` and
`makemigrations --check` must pass.

Released under the [MIT License](LICENSE).
