import pytest
from django.core.cache import cache

from accounts.models import User
from tickets.models import Organization
from tickets.repos import assignees_repo, tickets_repo
from tickets.repos.suggestion_comments_repo import create_comment as create_suggestion_comment
from tickets.repos.suggestion_votes_repo import vote_on_suggestion
from tickets.repos.suggestions_repo import create_suggestion, transition_suggestion
from tickets.services.suggestion_permissions import compute_timeline_side
from tickets.types.dto import TicketDraft


@pytest.fixture(autouse=True)
def _clear_rate_limit_cache():
    """Clear the cache before each test to prevent rate limit state leaking."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def org(db):
    """CLIENT organization with domain restrictions."""
    return Organization.objects.create(
        name="Test Corp",
        slug="testcorp",
        tier="client",
        allowed_email_domains=["testcorp.example.com"],
    )


@pytest.fixture
def user(db, org):
    """End user linked to org."""
    return User.objects.create_user(
        email="alice@testcorp.example.com",
        password="testpass123",
        first_name="Alice",
        last_name="Test",
        organization=org,
    )


@pytest.fixture
def unlinked_user(db):
    """User with no organization."""
    return User.objects.create_user(
        email="bob@example.net",
        password="testpass123",
        first_name="Bob",
        last_name="Solo",
    )


@pytest.fixture
def staff_user(db, org):
    """Staff user."""
    return User.objects.create_user(
        email="tech@testcorp.example.com",
        password="testpass123",
        first_name="Tech",
        last_name="Support",
        role="staff",
        organization=org,
    )


@pytest.fixture
def authenticated_client(client, user):
    """Django test client logged in as user."""
    client.force_login(user)
    return client


@pytest.fixture
def acme_org(db):
    """Acme Corp organization."""
    org, _ = Organization.objects.get_or_create(
        slug="acme",
        defaults={
            "name": "Acme Corp",
            "tier": "client",
            "allowed_email_domains": ["acme.example.org"],
        },
    )
    return org


@pytest.fixture
def acme_user(db, acme_org):
    """End user linked to the Acme (service-line) org."""
    user, created = User.objects.get_or_create(
        email="dave@acme.example.org",
        defaults={
            "first_name": "Dave",
            "last_name": "Acme",
            "organization": acme_org,
        },
    )
    if created:
        user.set_password("testpass123")
        user.save()
    return user


@pytest.fixture
def authenticated_acme_client(client, acme_user):
    """Django test client logged in as Acme (service-line org) user."""
    client.force_login(acme_user)
    return client


@pytest.fixture
def staff_authenticated_client(client, staff_user):
    """Django test client logged in as staff user."""
    client.force_login(staff_user)
    return client


@pytest.fixture
def admin_user(db, org):
    """Admin user linked to org."""
    return User.objects.create_user(
        email="m6r1_admin@testcorp.example.com",
        password="testpass123",
        first_name="Admin",
        last_name="Boss",
        role="admin",
        organization=org,
    )


@pytest.fixture
def admin_authenticated_client(client, admin_user):
    """Django test client logged in as admin user."""
    client.force_login(admin_user)
    return client


@pytest.fixture
def client_manager_user(db, org):
    """Extra staff user linked to org (used in permission tests)."""
    return User.objects.create_user(
        email="m6r1_cmgr@testcorp.example.com",
        password="testpass123",
        first_name="Manager",
        last_name="Client",
        role="staff",
        organization=org,
    )


@pytest.fixture
def second_staff_user(db, org):
    """Second staff user for assignment tests."""
    return User.objects.create_user(
        email="tech2@testcorp.example.com",
        password="testpass123",
        first_name="Senior",
        last_name="Tech",
        role="staff",
        organization=org,
    )


@pytest.fixture
def org_admin_user(db, org):
    """End user who is an org admin."""
    return User.objects.create_user(
        email="orgadmin@testcorp.example.com",
        password="testpass123",
        first_name="OrgAdmin",
        last_name="Test",
        organization=org,
        is_org_admin=True,
    )


@pytest.fixture
def org_admin_authenticated_client(client, org_admin_user):
    """Django test client logged in as org admin."""
    client.force_login(org_admin_user)
    return client


@pytest.fixture
def second_org(db):
    """A second organization for cross-org tests."""
    return Organization.objects.create(
        name="Other Corp",
        slug="othercorp",
        tier="client",
        allowed_email_domains=["othercorp.example.com"],
    )


@pytest.fixture
def second_org_user(db, second_org):
    """End user linked to second org."""
    return User.objects.create_user(
        email="carol@othercorp.example.com",
        password="testpass123",
        first_name="Carol",
        last_name="Other",
        organization=second_org,
    )


@pytest.fixture
def inactive_user(db, org):
    """Inactive user awaiting approval."""
    return User.objects.create_user(
        email="inactive@testcorp.example.com",
        password="testpass123",
        first_name="Inactive",
        last_name="User",
        organization=org,
        is_active=False,
    )


# ─── Suggestion Board fixtures (Phase 1) ───────────────────────────────


@pytest.fixture
def suggestion(db, org_admin_user):
    """A basic OPEN suggestion authored by org_admin_user."""
    return create_suggestion(
        title="Add dark mode to the dashboard",
        body="It would be nice to have a dark mode option in the settings.",
        body_rendered="<p>It would be nice to have a dark mode option in the settings.</p>",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )


@pytest.fixture
def shipped_suggestion(db, org_admin_user, staff_user):
    """A SHIPPED suggestion (for testing non-open behaviour).

    Walks the valid transition path: open -> planning -> in_progress -> shipped.
    """
    s = create_suggestion(
        title="Export tickets as CSV",
        body="We need to export tickets to CSV for auditing.",
        body_rendered="<p>We need to export tickets to CSV for auditing.</p>",
        author_id=org_admin_user.id,
        author_organization_id=org_admin_user.organization_id,
    )
    transition_suggestion(s.id, new_status="planning", actor_id=staff_user.id)
    transition_suggestion(s.id, new_status="in_progress", actor_id=staff_user.id)
    return transition_suggestion(s.id, new_status="shipped", actor_id=staff_user.id)


@pytest.fixture
def second_org_admin_user(db, second_org):
    """An is_org_admin=True user in second_org (for cross-org anonymity tests)."""
    return User.objects.create_user(
        email="admin@othercorp.example.com",
        password="testpass123",
        first_name="Second",
        last_name="OrgAdmin",
        organization=second_org,
        is_org_admin=True,
    )


@pytest.fixture
def suggestion_with_votes(db, suggestion, org_admin_user, second_org_user, staff_user):
    """A suggestion with 3 votes from 3 distinct users (per spec §7.6).

    second_org_user is a plain end_user; the repo layer of vote_on_suggestion
    only validates suggestion.status == "open" and does NOT enforce user role
    (permission lives in the view layer).
    """
    vote_on_suggestion(user_id=org_admin_user.id, suggestion_id=suggestion.id)
    vote_on_suggestion(user_id=second_org_user.id, suggestion_id=suggestion.id)
    vote_on_suggestion(user_id=staff_user.id, suggestion_id=suggestion.id)
    return suggestion


@pytest.fixture
def suggestion_with_comments(db, suggestion, staff_user, org_admin_user):
    """Suggestion with a staff comment (left) and an org_admin comment (right)."""
    create_suggestion_comment(
        suggestion_id=suggestion.id,
        author_id=staff_user.id,
        body="Great idea, we'll look into this.",
        body_rendered="<p>Great idea, we'll look into this.</p>",
        timeline_side=compute_timeline_side("staff"),
    )
    create_suggestion_comment(
        suggestion_id=suggestion.id,
        author_id=org_admin_user.id,
        body="Thanks for considering it!",
        body_rendered="<p>Thanks for considering it!</p>",
        timeline_side=compute_timeline_side("end_user"),
    )
    return suggestion


@pytest.fixture
def assigned_ticket(db, user, staff_user):
    """A ticket with one assignee (staff_user). Phase 5+ multi-assignee fixture."""
    draft = TicketDraft(
        title="Assigned ticket fixture",
        description="x" * 50,
        pathway="issue",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=user.organization_id,
    )
    ticket = tickets_repo.create_ticket(draft, actor_id=user.id)
    assignees_repo.add_assignee(ticket_id=ticket.id, user_id=staff_user.id)
    return ticket


@pytest.fixture
def multi_assignee_ticket(db, user, staff_user, second_staff_user, admin_user):
    """A ticket with three assignees added in order. Cache = admin_user (most recent)."""
    draft = TicketDraft(
        title="Multi-assignee fixture",
        description="x" * 50,
        pathway="issue",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=user.organization_id,
    )
    ticket = tickets_repo.create_ticket(draft, actor_id=user.id)
    for u in (staff_user, second_staff_user, admin_user):
        assignees_repo.add_assignee(ticket_id=ticket.id, user_id=u.id)
    return ticket
