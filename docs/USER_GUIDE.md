# User guide

How to use the portal day to day. Read the part that matches who you are:

1. [Clients](#part-1-clients): people who raise tickets
2. [Organization admins](#part-2-organization-admins): client team leads
3. [Staff](#part-3-staff): your support team
4. [Administrators](#part-4-administrators): portal admins and the superuser
5. [Known issues](#known-issues)

Installation, configuration and branding are covered in the [README](../README.md). This guide
uses the default placeholder names; your portal shows your own brand instead.

**Who's who**

| Role | Where they start | What they mainly do |
|---|---|---|
| Client (`end_user`) | `/tickets/`, their ticket list | Open tickets, follow and comment on them |
| Org admin (a client with **Organization Admin** ticked) | `/tickets/` | All of the above for their whole organization, plus a dashboard, team page and the suggestion board |
| Staff (`staff`) | `/tickets/queue/` | Triage, assign, work and resolve tickets from every organization |
| Admin (`admin`) | `/tickets/queue/` | Everything staff can do, plus reclassifying, removing participants and permanently deleting comments |
| Superuser | `/admin/`, the Django admin | Create organizations, change a user's organization, and other raw data fixes. Superusers can't use the portal itself |

Ticket references look like `TK-48291057` and suggestion references like `SG-12`.

---

## Part 1: Clients

### 1.1 Getting access

1. Open `https://<your portal>/workspace/`, type your organization's **workspace name** (for example
   `acme`) and press **Continue**. You can also go straight to `/w/acme/`.
2. On the workspace page choose **Create Account** and fill in email, first name, last name and
   a password (twice). Django's standard password rules apply: not too short, not too common, not
   all numbers, and not too similar to your name or email.
3. What happens next depends on your email address:
   - If its domain is one your organization trusts (for example `@acme.example.org`), you're signed in straight
     away.
   - Otherwise you see **Pending verification**. The support team or your organization admin has to
     approve you first. You won't get an email when that happens, so just try signing in later. Until
     then, sign-in reports "Invalid email or password."
4. Next time, sign in at `/w/acme/login/` (it only accepts members of that workspace) or at
   `/accounts/login/`.

**Forgot your password?** Use **Forgot your password?** on the sign-in page. The reset link is valid
for 1 hour.

**Profile.** The user menu (top right) has **Profile**, which shows your name, email,
organization and join date. It's read-only. To change your name or email, ask the support team;
to change your password, use the reset link.

### 1.2 Opening a ticket

Click **+ New Ticket** in the header.

1. **Service area** (only if your organization is set up for it): choose **Product Support**
   or **IT / General Support**.
2. **Type of request:**

   | Card | Use it for | Shown |
   |---|---|---|
   | **Open a Ticket** | Something is broken or needs attention | Always |
   | **Ask a Question** | How do I...? / I need guidance | Always |
   | **Services** | I need something done or set up | IT / General Support only |

   Feature ideas go on the suggestion board (see [2.4](#24-suggestion-board)), not in a ticket.
3. **Fill in the form.** It's the same for all three types:

   | Field | Required | Notes |
   |---|---|---|
   | Subject | Yes | 3–300 characters, like an email subject |
   | Describe the issue or request | Yes | At least 10 characters. Paste exact error text |
   | Who is affected? | Yes | A name, customer ID or email, or "myself" |
   | What outcome do you need? | Yes | What "done" looks like |
   | What have you already checked or tried? | Yes | "Nothing yet" is fine |
   | How many people are affected? | Yes | One person / Several people / Everyone / I'm not sure |
   | URL where this happens | No | Free text |
   | Attachments | No | Up to 10 files, 25 MB each: images, PDF, text, CSV, ZIP, Word, Excel, video |
   | CC others | No | Comma-separated emails. They get updates and can open the ticket |

   You don't set urgency; the support team does when they review the ticket.
4. Press **Submit Ticket**. A checklist asks whether you included the URL, the exact error, who is
   affected and what you tried. Choose **Let me add more info** or **Submit ticket**. Tickets
   without enough detail may be cancelled as "Insufficient Context".
5. You'll see **Ticket Created** with your reference, and you'll get a "Ticket created" email.

You can submit up to 10 tickets per hour.

### 1.3 Your ticket list (`/tickets/`)

- **Which tickets:** the ones you opened, plus tickets you've been CC'd on (marked **CC**). Organization
  admins see every ticket in their organization.
- **Columns:** Ref, Title, Type, Status, Urgency, Assignee, Created. Click a column heading to sort.
- **Search** matches the title, description, people, organization and the reference (`TK-48291057`,
  or just the number).
- **Filters:** status, urgency and type, plus **Clear filters**.
- **Hide: Resolved / Cancelled.** These checkboxes are saved to your account and stay set between visits.

**Statuses**

| Status | Meaning |
|---|---|
| New | Waiting for the support team to look at it |
| Reviewed | Categorized and prioritized, waiting for someone to pick it up |
| In Progress | Someone is working on it |
| Resolved | Done |
| Cancelled | Closed without being done (shown in place of Resolved) |

### 1.4 Following a ticket

Open a ticket from the list to see its details, your original answers ("Reporter's context"),
attachments, the people CC'd, and the **Activity** timeline. The page checks for new comments every
30 seconds and shows a banner when there are some.

**Commenting**
- Write in **Add a Comment**. The box supports Markdown, with toolbar buttons for bold, italics, lists,
  code and links, plus **Preview**. Drafts are saved in your browser, so an accidental reload offers
  **Restore**.
- **@mentions:** type `@` and part of a name. You can mention people on the ticket, people in your
  organization and the support team. A mentioned person is CC'd automatically.
- **Reply** to a specific comment, then open the conversation with **See Thread**.
- **Attachments:** up to 10 files per comment, 25 MB each. Files that are too big or of an
  unsupported type are skipped with a warning; the comment still posts.
- You can post up to 30 comments per hour.

**Editing**
- **Edit** your own comments at any time. Edited comments show *(edited)* and **View history**.
- **Delete** your own comments. Other clients stop seeing them; your organization admin sees "This
  comment was removed", and the support team can still read them.
- If you opened the ticket, you can **Edit** its description. Earlier versions stay in **View history**.

**People on the ticket**
- **Add CC** adds anyone by email. They get updates and can open the ticket.
- **Leave** removes yourself, and with it your access, if you were only CC'd.

**Cancelling.** The person who opened a ticket, or their organization admin, can press **Cancel
Ticket** while it's not yet resolved.

**After it's resolved.** Clients can't reopen a ticket. If the problem is back, add a comment on the
resolved ticket: the support team sees a "Client has responded after resolution" alert and can reopen
it. For a new problem, open a new ticket.

**What clients never see:** internal staff notes, developer stacktrace comments, urgency
calculations, SLA timers, labels, checklists, custom fields and the AI triage panel.

### 1.5 Emails

| You get an email when… | If you are… |
|---|---|
| A ticket is created | The person who opened it |
| The status changes, it's resolved or cancelled | Requester, CC'd, assignee |
| Someone posts a public comment | Requester, CC'd, assignee, or @mentioned (not the author) |

Every email has an **Unsubscribe** link that opens a confirmation page; nothing changes until you
press the button.

- **Per-ticket unsubscribe** stops that ticket's emails. **If you were only CC'd, it also removes your
  access to the ticket.**
- **Unsubscribe from all** stops every notification email. The link works for 90 days. There's
  no button to turn emails back on, so ask the support team. Password-reset emails are never
  affected.

---

## Part 2: Organization admins

An organization admin is a client user with **Organization Admin** ticked. The support team or
another organization admin can turn it on. You get everything in Part 1, plus the following.

### 2.1 All of your organization's tickets

Your ticket list, ticket pages, comments and CC lists cover every ticket from your organization,
not just your own. When the support team opens a ticket **on behalf of** your organization, you get a
"Ticket created on behalf of…" email, and if nobody from your organization was CC'd, every organization
admin is added to the ticket's CC list.

### 2.2 Dashboard (`/tickets/dashboard/org/`)

The **Dashboard** link in the header opens a report for your organization only.

- **From / To**, then **Apply**. This filters by when tickets were created and defaults to the last 30 days.
- **Cards:**
  - **Total Tickets**
  - **Open Tickets**: New, Reviewed and In Progress
  - **SLA Compliance**: the share of SLA targets met. Green is 80% or more, amber 60% or more, red below that
  - **Avg Resolution**
- **SLA bars:** **First Response** and **Resolution** (see [3.7](#37-sla-targets)).
- **Charts:**
  - **Status Distribution**
  - **Urgency Distribution**
  - **Open Ticket Age Distribution**: how long currently open tickets have been open, in buckets
    from `< 1 day` up to `30+ days`. It ignores the date filter.
- **Tables:** By Status, By Urgency, By Category, and By Service Line (when it applies).
- **Export CSV** downloads `tickets_export.csv`, always limited to your organization.
  It has 21 columns: reference, title, status, urgency, category, people, timestamps, comment count and more.

### 2.3 Team (`/settings/team/`)

The **Team** link lists everyone in your organization. For each person you can:
- **Make Admin / Remove Admin**. You can't change your own admin status.
- **Activate / Deactivate**. Activating someone whose sign-up is pending approves them; deactivating
  blocks their sign-in. Be careful not to deactivate yourself, because nothing stops you.

You can't invite people (they sign up through your workspace link, `/w/<slug>/`), change roles or
delete accounts. Ask the support team for those.

### 2.4 Suggestion board

**Suggestions** in the header opens `/tickets/suggestions/` in a new tab. The board is shared by
**every client organization**, and only organization admins and the support team can use it.

- **+ New Suggestion:** a title (up to 300 characters), a body (Markdown), and up to 10 attachments.
  The support team is emailed.
- **Voting:** you have **one vote for the whole board**. Voting on another suggestion moves it, and
  the **My Vote** pill shows where it is. Only **Open** suggestions take votes.
- **Statuses:**

  | Status | Meaning |
  |---|---|
  | Open | Taking votes |
  | Planning | Accepted for planning |
  | In Progress | Being built |
  | Shipped | Done |
  | Declined | Not planned |

  When a suggestion leaves Open, **its votes are cleared**. The author, voters and commenters get an email.
- **Comments:** the support team's replies appear on the left, client comments on the right.
- **Privacy:** other organizations never see who wrote a suggestion. Other clients' comments
  show as "Client Admin" and their organization is hidden, on the board and in emails. The support
  team sees real names.
- **Your own suggestion:** you can edit or delete it while it's still Open and has no comments.
  You can edit or delete your own comments at any time.
- **Hide: Shipped / Declined** checkboxes keep the board short.

---

## Part 3: Staff

### 3.1 Getting around

| Header link | Page |
|---|---|
| **Tickets** | The ticket queue or the kanban board, whichever you used last |
| **Pending** (red badge) | Sign-ups waiting for approval (see [4.1](#41-approving-sign-ups)) |
| **Users** | User management (see [4.2](#42-users)) |
| **Dashboard** | Reporting across all organizations (see [4.5](#45-dashboard-and-csv-export)) |
| **Suggestions** | The suggestion board |
| **+ New Ticket** | Open a ticket, for yourself or on behalf of a client |
| ⤢ | Full-screen mode for any page. The browser remembers it; if it drops out, a **Re-enter fullscreen** pill appears |

### 3.2 The queue (`/tickets/queue/`)

- **Shows** every ticket from every organization, 25 per page, newest first.
- **Columns:** Ref, Title (with unread count and labels), Requester, Organization (with a
  **Product** or **General IT** badge), Assignee, Status, Urgency, Created, Last Activity, SLA.
  Some columns only appear on wide screens.
- **Sorting:** click a heading, and click again to reverse. Sort Urgency twice to put Critical first.
- **Search** covers the title, description, requester, organization, assignees and the reference number.
- **Filters:** status, urgency, type, and **Hide: Resolved / Cancelled** (saved to your account).
  To filter by organization, assignee or label, use the board.
- **Assignee column:** shows "Alice +2" style, and clicking it lists everyone assigned.
- **Table / Board** switches views, keeping your search and filters.

### 3.3 Working a ticket, start to finish

```text
New ──Review/Classify──▶ Reviewed ──assign someone──▶ In Progress ──Resolve──▶ Resolved
```

1. **Read it.** Check the description, **Reporter's context**, attachments, and the **AI Triage** panel
   if AI is switched on.
2. **Classify it.** In the **Classify** panel, pick **Category**, **Subcategory** and **Urgency**
   (or leave **Auto-compute**, which uses the subcategory's lowest urgency), then press **Classify**.
   For subcategory "Other" you must fill in **Please describe**.
   - Classifying a New ticket moves it to **Reviewed**. That stops the **first-response** SLA
     clock, and the client gets a status email.
   - Alternatively, press **Accept All Suggestions** in the AI panel. It does the same with the
     AI's suggested category and urgency.
   - Only **admins** can reclassify a ticket that already has a category.
3. **Assign it.** In **Assignees**, pick from **Select staff...** and press **Add**. A ticket can
   have up to **5** assignees, all equal. Assigning someone to a **Reviewed** ticket moves it to
   **In Progress** automatically, and the new assignee is emailed.
4. **Work it.** Talk to the client with public comments and to colleagues with internal notes (see
   [3.4](#34-comments)). Use checklists, labels, due dates and custom fields as needed.
5. **Resolve it.** Press **Resolve**, optionally write a **Resolution Summary** (it's posted as a
   "Resolution" comment), then **Confirm Resolve**. Or use **Post & Resolve** in the comment box.

**Status buttons**

| Status | Buttons |
|---|---|
| New | **Review**, which needs a category (classify first), and **Cancel** |
| Reviewed | **Start Work**, greyed out until someone is assigned, and **Cancel** |
| In Progress | **Resolve**, **Back to Review**, **Cancel** |
| Resolved | **Reopen**, which moves it to In Progress and alerts the triage email list |

If someone else changed the ticket at the same moment, you'll see "This ticket was modified by another
user". Refresh and try again.

**The other panels on the ticket page**

| Panel | What you can do |
|---|---|
| Pathway (pencil icon) | Change the ticket type |
| SLA Status | See first-response and resolution time used against the target, e.g. `2h 30m / 4h` |
| Due Date | Set or clear a date. Shows Approaching (under 24 h left), Overdue or Met |
| Labels | Add from **Select a label...**, remove with ×. Create labels in [4.3](#43-labels) |
| Custom Fields | Fill in your organization-wide extra fields and **Save** each |
| Checklists | **Add Checklist**, add items, tick them off, edit an item (pencil), delete a whole checklist |
| Invited Participants | **Add CC** by email. Only **admins** can remove other people; anyone can **Leave** |
| Description | **Edit** it; every version is kept |
| Activity | Comments plus system events. **Hide System Events**, **Search comments...** |

### 3.4 Comments

Staff choose a comment type above the box:

| Type | Who sees it | Who's emailed |
|---|---|---|
| **Public Comment** | Everyone on the ticket | Requester, assignees, CC'd and @mentioned people |
| **Internal Note** | Staff only, attachments included | Staff participants and @mentioned staff |
| **On Behalf** | Everyone; shown on the client's side as "On behalf of {organization}" | As for public comments |
| **/\*Stacktrace\*/** | Only people listed in `STACKTRACE_ALLOWED_EMAILS` | Only @mentioned people on that list |

- **@mentions** add the person to the ticket: as CC from a public comment, or as **BCC** (staff only see
  this badge) from an internal note. **Don't @mention a client in an internal note.** It makes them a
  participant, which gives them access to the ticket page, though not to the note.
- **Post & Mark In Progress / Post & Resolve:** the arrow beside **Post Comment** posts and changes
  status in one step.
- **Replies and threads** work on public and on-behalf comments, not on internal notes.
- **Editing:** only the author can edit a comment, even admins can't edit others'.
  - Authors can soft-delete their own comments.
  - **Admins** can **Permanently Delete** any comment, which also removes its history.
- Limits: 50,000 characters per comment, 10 attachments of 25 MB each, and 30 comments per hour per person.

### 3.5 AI triage

AI triage only appears when `AI_TRIAGE_API_KEY` is set. When a ticket is created, the AI reads it
together with the organization's **client profile**. The **AI Triage** panel then shows:
- **Suggested Classification**: category, subcategory and urgency
- **Confidence**: red below 40%, amber below 70%, green otherwise
- **Reasoning**
- **Follow-up Questions**: missing information you may want to ask the client for
- **Triage Summary**

**Accept All Suggestions** classifies the ticket with these values. **Re-analyze** runs the AI again
without changing the classification; once a ticket is classified, only admins can re-analyze it. If
the AI is unavailable, tickets are created normally and the panel offers **Run Analysis**.

### 3.6 Opening a ticket for a client

Use **+ New Ticket**, pick a type, then choose the client in the amber **Open on behalf of** box,
which defaults to "My own ticket". If that client is set up with service lines, also pick
**Service Type**.

The ticket then belongs to the client's organization, with you as the requester. It shows "Opened by
you on behalf of {organization}". If you didn't CC anyone from the client, all of their organization
admins are CC'd automatically and emailed.

### 3.7 SLA targets

| Urgency | First response | Resolution |
|---|---|---|
| Critical | 1 hour | 8 hours |
| High | 4 hours | 24 hours |
| Medium | 12 hours | 48 hours |
| Low | 24 hours | 72 hours |
| Unset | — | — |

- **First response** means the ticket reached **Reviewed**, by Review, Classify or AI accept. A
  comment alone does **not** count.
- **Resolution** runs from creation to Resolved or Cancelled.
- Times are wall-clock hours, not business hours.
- **At Risk** means 80% of the time has been used.
- Changing urgency recalculates the targets.
- Reopening keeps the original start time.

SLA status appears in the queue, on the ticket page, on board cards, as a board swimlane and on the
dashboard.

### 3.8 Tickets from your own team

Tickets raised by members of your operator organization (`STAFF_ORG_SLUGS`) are operator-internal.
On these, **Internal Note** and **On Behalf** are hidden, and a **Side:** picker lets each comment sit
on the **Technical Team** (left) or **Stakeholder / Requester** (right) side of the timeline. This is
useful when your own colleagues are the "client".

### 3.9 Kanban board (`/tickets/board/`)

- **Columns:** Status (default), Organisation or Urgency.
- **Swimlanes:** None, Urgency, Organisation, Assignee, Status, Service Line or SLA Status. A ticket with
  several assignees appears in each of their lanes. Empty lanes are hidden, and lanes can be collapsed.
- **Sort:** Urgency (default), Created, Updated, Title or Due Date, plus a direction toggle.
- **Filters:** search, status, urgency, type, organisation, assignee, label, and **Hide: Resolved /
  Cancelled**.
- **Remembered settings:** columns, swimlanes and sort are remembered. Filters are not.
- **Capacity:** the board shows up to 500 tickets. Narrow it with filters if you see the banner.
- **Cards show:**
  - an urgency stripe (red, amber, blue, grey)
  - the reference, a due-date badge and the unread count
  - up to 3 labels and 2 custom-field values
  - the organization, type, assignee initials, SLA badge and last activity
  - checklist progress

  Cards fade as they go quiet: after 1, 3 and 7 days without activity.
- **Quick actions:** hover a card and click **…**:

  | Status | Actions |
  |---|---|
  | New | **Classify →**, which opens the ticket |
  | Reviewed | **Select staff...** and **Assign**. This *replaces* the current assignees and starts work |
  | In Progress | **Resolve** (no summary), **Back to Review** |
  | Resolved | **Reopen** |
  | Any open ticket | **Cancel** |
  | Always | **Due date** with **Set**, and **View Detail →** |

- There is **no drag-and-drop**: move cards with the quick actions.
- **On a phone** the board shows one column at a time, as tabs.

### 3.10 Suggestion board, staff side

See [2.4](#24-suggestion-board) for how the board works. Staff additionally:
- see the **Author** and **Organization** columns and real names
- change status with **Transition to...** and **Go**. Allowed moves: Open → Planning or Declined;
  Planning → In Progress or Open; In Progress → Shipped or Planning; Declined → Open. Shipped is final.
- edit or delete any comment, and soft-delete any suggestion. A deleted suggestion disappears from the
  board, but staff can still open it by its address
- see an **Event log** at the bottom of each suggestion

### 3.11 Limits you might hit

If you go over a limit, you'll see a **Too Many Requests** page. Wait a minute and try again.

| Action | Limit per person |
|---|---|
| Comments | 30 per hour |
| New tickets | 10 per hour |
| Most ticket actions (status, assign, classify, labels, due date, …) | 30 per minute each |
| AI re-analyze | 5 per minute |

---

## Part 4: Administrators

Portal **admins** (`role=admin`, created by `setup_portal`) and staff share these screens.
**Superuser** tasks are marked.

### 4.1 Approving sign-ups

**Pending** (`/staff/pending/`) lists accounts that aren't active yet: new sign-ups from untrusted
email domains, and also anyone who was deactivated.
- **Approve** activates the account. No email is sent, so let the person know.
- **Reject** **deletes** the account permanently. It refuses if the person has tickets; deactivate
  them instead.

To stop approving people from a domain one by one, add the domain to the organization's **Allowed
email domains** (see [4.6](#46-django-admin-superuser)).

### 4.2 Users

**Users** (`/staff/users/`) lists every portal user, 25 per page, with search and filters for
organization, role and status. **Edit** changes three things:
- **Role**: End User, Staff or Admin
- **Organization Admin**: client team-lead rights
- **Active**: whether they can sign in

Notes:
- **Any staff member can make someone an admin.** There's no staff/admin distinction on this screen,
  so keep the staff role to people you trust.
- You can't downgrade yourself to End User or remove your own Organization Admin flag.
- A user's **organization**, name and email are changed in the Django admin ([4.6](#46-django-admin-superuser)).

### 4.3 Labels

**Manage Labels** on the kanban board (`/tickets/labels/`):
- **Create:** set **Name**, **Colour**, an optional **Description**, and **Scope** (global, or one organization).
- **Edit:** name and colour only.
- **Delete:** removes the label from every ticket.

Labels are only visible to staff. Scope only affects name uniqueness: every label can be used on
every ticket.

### 4.4 Custom fields

Open `/tickets/custom-fields/` directly; no menu links to it. **Create Field**:
- **Name**
- **Type**: Text, Number, Dropdown (comma-separated **Options**), Checkbox or Date
- **Scope**

Fields appear on every ticket page for staff, and the first two filled-in values appear on board cards.
Fields can't be edited or deleted from the portal yet, and **Checkbox fields don't work** (see
[Known issues](#known-issues)). Use a Dropdown with `Yes,No` instead.

### 4.5 Dashboard and CSV export

The **Dashboard** (`/tickets/dashboard/`) is the organization dashboard described in
[2.2](#22-dashboard-ticketsdashboardorg) across **all** organizations. It adds:
- an **Organization** filter
- a **By Organization** table, which always covers every organization

**Export CSV** respects the date range and organization filter.

### 4.6 Django admin (superuser)

Sign in at `/admin/` with the account from `createsuperuser`. Superusers are kept out of the portal,
so use your portal admin account for everything else.

| Task | Where |
|---|---|
| Add a client organization | **Organizations → Add**: name, slug (the workspace address `/w/<slug>/`), tier, **Allowed email domains** as a JSON list like `["acme.example.org"]`, and optionally a **Client profile** (background text for AI triage) |
| Turn off an organization | Untick **Is active**: its workspace pages stop working |
| Move a user to another organization | **Users → (user) → Organization** |
| Turn a user's emails back on | **Users → (user) → Notifications → Global unsubscribe** (untick) |
| Look up raw tickets, comments, events | **Tickets**, **Comments**, **Event logs** (read-mostly) |

**Tier** (Client, Prospect, Demo, Individual) is a label that staff see next to the organization
name on a ticket. It doesn't change what the organization can do. Whether an organization chooses
between Product and IT / General support is controlled by the `SERVICE_LINE_ORG_SLUGS` setting.

### 4.7 SLA check job

`uv run python manage.py check_sla` (run it from cron; see the README) checks every unresolved
ticket and writes:
- a `SLA BREACHED: TK-…` warning per breached ticket and an `SLA AT RISK: TK-…` line per at-risk
  ticket, to `logs/app.log` and to the job's output
- a summary line: `SLA check complete: N ticket(s) checked — X breached, Y at risk, Z on track`

It doesn't send emails or change tickets.

---

## Known issues

These are current limitations of the code, listed so nobody is surprised. Contributions are welcome.

- **Checkbox custom fields** show no input and always save as unticked. The "Show on card" and
  "Filterable" options are stored but not used yet.
- **Custom fields can't be edited or deleted** in the portal, and the page isn't linked from any menu.
- **Kanban WIP limits** (`KANBAN_WIP_LIMITS` in settings) are not displayed on the board.
- **Classify** has no impact or risk-flag inputs, so **Auto-compute** urgency is always the
  subcategory's minimum. Choose an urgency yourself when it matters.
- **First-response SLA** stops when a ticket is reviewed, not when someone first replies.
- **Clients can't reopen** resolved tickets; staff reopen them (see [1.4](#14-following-a-ticket)).
- **Per-ticket unsubscribe** also removes a CC'd person's access to the ticket.
- **Pending** lists deactivated users too, and **Reject** deletes. Rejecting a deactivated user who
  wrote a suggestion fails with an error.
- **No approval email** is sent when a sign-up is approved.
- **Organization logos** can be uploaded in the Django admin but aren't shown anywhere yet.
- The **CSV export** lists only one assignee per ticket.
- **Status names in emails** are raw values (`in_progress`, `triaged`), and a cancellation reads as a
  change to `resolved`.
- **Label and custom-field scope** only affects naming; all of them can be used on every ticket.
- The **profile page** is read-only: there's no in-app password change or email preferences.
- There's no guard against a user (in **Users** or **Team**) deactivating their own account.
