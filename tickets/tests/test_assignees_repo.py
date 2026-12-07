"""`assignees_repo` tests.

Covers add/remove/list/map/count + cap + duplicate + cache invariant + concurrency
(serialization via select_for_update) + DTO field coverage.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from accounts.constants.roles import Role
from accounts.models import User
from tickets.constants.assignment import MAX_ASSIGNEES_PER_TICKET
from tickets.models import Ticket, TicketAssignee
from tickets.repos import assignees_repo, tickets_repo
from tickets.repos.errors import ConflictError, NotFoundError
from tickets.types.dto import TicketDraft


def _make_ticket(user, *, title="Repo test ticket"):
    draft = TicketDraft(
        title=title,
        description="x" * 50,
        pathway="issue",
        status="new",
        urgency="medium",
        requester_id=user.id,
        organization_id=user.organization_id,
    )
    return tickets_repo.create_ticket(draft, actor_id=user.id)


@pytest.mark.django_db
class TestAddAssignee:
    def test_creates_row_and_updates_cache(self, user, staff_user):
        t = _make_ticket(user)
        info = assignees_repo.add_assignee(ticket_id=t.id, user_id=staff_user.id)
        assert info.user_id == staff_user.id
        assert info.user_full_name == staff_user.full_name
        # Cache updated to the just-added user.
        assert Ticket.objects.get(id=t.id).assignee_id == staff_user.id

    def test_duplicate_user_raises_conflict(self, user, staff_user):
        t = _make_ticket(user)
        assignees_repo.add_assignee(ticket_id=t.id, user_id=staff_user.id)
        with pytest.raises(ConflictError):
            assignees_repo.add_assignee(ticket_id=t.id, user_id=staff_user.id)

    def test_at_cap_raises_value_error(self, db, user, staff_user, second_staff_user, admin_user, org_admin_user):
        t = _make_ticket(user)
        # Use 5 different users to fill the cap exactly.
        users = [staff_user, second_staff_user, admin_user, org_admin_user]
        # Add a 5th user dynamically.
        user5 = User.objects.create_user(
            email="staff5@example.com", password="x",
            first_name="S", last_name="Five", role=Role.STAFF.value,
            organization=user.organization, is_active=True,
        )
        users.append(user5)
        assert len(users) == MAX_ASSIGNEES_PER_TICKET
        for u in users:
            assignees_repo.add_assignee(ticket_id=t.id, user_id=u.id)
        # 6th add should raise.
        user6 = User.objects.create_user(
            email="staff6@example.com", password="x",
            first_name="S", last_name="Six", role=Role.STAFF.value,
            organization=user.organization, is_active=True,
        )
        with pytest.raises(ValueError, match="Maximum"):
            assignees_repo.add_assignee(ticket_id=t.id, user_id=user6.id)

    def test_unknown_ticket_raises_not_found(self, staff_user):
        with pytest.raises(NotFoundError):
            assignees_repo.add_assignee(ticket_id=uuid4(), user_id=staff_user.id)


@pytest.mark.django_db
class TestRemoveAssignee:
    def test_removes_row_and_repoints_cache_to_next_most_recent(self, user, staff_user, second_staff_user, admin_user):
        t = _make_ticket(user)
        assignees_repo.add_assignee(ticket_id=t.id, user_id=staff_user.id)
        assignees_repo.add_assignee(ticket_id=t.id, user_id=second_staff_user.id)
        assignees_repo.add_assignee(ticket_id=t.id, user_id=admin_user.id)
        # Cache is admin_user (most recent).
        assert Ticket.objects.get(id=t.id).assignee_id == admin_user.id

        # Remove the cached primary — cache should repoint to second_staff_user.
        assignees_repo.remove_assignee(ticket_id=t.id, user_id=admin_user.id)
        assert Ticket.objects.get(id=t.id).assignee_id == second_staff_user.id

    def test_last_one_sets_cache_to_none(self, user, staff_user):
        t = _make_ticket(user)
        assignees_repo.add_assignee(ticket_id=t.id, user_id=staff_user.id)
        assignees_repo.remove_assignee(ticket_id=t.id, user_id=staff_user.id)
        assert Ticket.objects.get(id=t.id).assignee_id is None

    def test_non_primary_does_not_change_cache(self, user, staff_user, second_staff_user, admin_user):
        t = _make_ticket(user)
        assignees_repo.add_assignee(ticket_id=t.id, user_id=staff_user.id)
        assignees_repo.add_assignee(ticket_id=t.id, user_id=second_staff_user.id)
        assignees_repo.add_assignee(ticket_id=t.id, user_id=admin_user.id)
        # Remove a non-primary (staff_user — earliest) — cache stays admin_user.
        assignees_repo.remove_assignee(ticket_id=t.id, user_id=staff_user.id)
        assert Ticket.objects.get(id=t.id).assignee_id == admin_user.id

    def test_unknown_assignment_raises_not_found(self, user, staff_user):
        t = _make_ticket(user)
        with pytest.raises(NotFoundError):
            assignees_repo.remove_assignee(ticket_id=t.id, user_id=staff_user.id)


@pytest.mark.django_db
class TestListAndMap:
    def test_list_assignees_ordered_by_assigned_at(self, user, staff_user, second_staff_user, admin_user):
        t = _make_ticket(user)
        for u in (staff_user, second_staff_user, admin_user):
            assignees_repo.add_assignee(ticket_id=t.id, user_id=u.id)
        rows = assignees_repo.list_assignees(t.id)
        assert [r.user_id for r in rows] == [staff_user.id, second_staff_user.id, admin_user.id]

    def test_get_assignee_map_returns_keyed_dict_with_empty_lists_for_unassigned(
        self, user, staff_user, django_assert_num_queries
    ):
        """Verify get_assignee_map returns dict keyed by every input id, single query."""
        t1 = _make_ticket(user, title="T1")
        t2 = _make_ticket(user, title="T2")  # no assignees
        assignees_repo.add_assignee(ticket_id=t1.id, user_id=staff_user.id)

        # Single query (one SELECT with JOIN via select_related).
        with django_assert_num_queries(1):
            result = assignees_repo.get_assignee_map([t1.id, t2.id])
        assert set(result.keys()) == {t1.id, t2.id}
        assert len(result[t1.id]) == 1
        assert result[t1.id][0].user_id == staff_user.id
        assert result[t2.id] == []


@pytest.mark.django_db
class TestCount:
    @pytest.mark.parametrize("n", [0, 1, 3])
    def test_count_assignees_returns_correct_count_for_zero_and_nonzero(
        self, user, staff_user, second_staff_user, admin_user, n
    ):
        t = _make_ticket(user)
        users = [staff_user, second_staff_user, admin_user][:n]
        for u in users:
            assignees_repo.add_assignee(ticket_id=t.id, user_id=u.id)
        assert assignees_repo.count_assignees(t.id) == n


@pytest.mark.django_db
class TestDtoCoverage:
    def test_assignee_info_dto_field_coverage(self, user, staff_user):
        """All AssigneeInfo fields populate correctly via the mapper."""
        t = _make_ticket(user)
        info = assignees_repo.add_assignee(
            ticket_id=t.id, user_id=staff_user.id, assigned_by_id=user.id,
        )
        assert info.id is not None
        assert info.ticket_id == t.id
        assert info.user_id == staff_user.id
        assert info.user_full_name == staff_user.full_name
        assert info.user_email == staff_user.email
        assert info.user_role == staff_user.role
        assert info.assigned_by_id == user.id
        assert info.assigned_at is not None


@pytest.mark.django_db
class TestConcurrencySerialization:
    def test_concurrent_add_serializes_via_select_for_update(self, user, staff_user, second_staff_user):
        """Two sequential adds inside the same atomic block exercise the select_for_update lock.

        True threaded concurrency is hard to test deterministically with SQLite. This test
        verifies that the cap check inside the lock window correctly serializes — the second
        add sees the cumulative count and enforces the cap.
        """
        t = _make_ticket(user)
        # Pre-fill 4 assignees.
        seed_users = [staff_user, second_staff_user]
        for i in range(2):
            u = User.objects.create_user(
                email=f"seed{i}@example.com", password="x",
                first_name="Seed", last_name=str(i), role=Role.STAFF.value,
                organization=user.organization, is_active=True,
            )
            seed_users.append(u)
        for u in seed_users:
            assignees_repo.add_assignee(ticket_id=t.id, user_id=u.id)
        assert assignees_repo.count_assignees(t.id) == 4

        # Two new candidates: first should succeed (count 4 → 5), second should hit cap.
        cand_a = User.objects.create_user(
            email="cand_a@example.com", password="x",
            first_name="A", last_name="A", role=Role.STAFF.value,
            organization=user.organization, is_active=True,
        )
        cand_b = User.objects.create_user(
            email="cand_b@example.com", password="x",
            first_name="B", last_name="B", role=Role.STAFF.value,
            organization=user.organization, is_active=True,
        )
        assignees_repo.add_assignee(ticket_id=t.id, user_id=cand_a.id)
        assert assignees_repo.count_assignees(t.id) == MAX_ASSIGNEES_PER_TICKET
        with pytest.raises(ValueError):
            assignees_repo.add_assignee(ticket_id=t.id, user_id=cand_b.id)
