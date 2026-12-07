"""`manage.py setup_portal` — bootstrap the operator org and a portal admin."""

from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings

from accounts.constants.roles import Role
from accounts.models import User
from tickets.models import Organization


def _run(*args):
    out = StringIO()
    call_command("setup_portal", *args, stdout=out)
    return out.getvalue()


@pytest.mark.django_db
class TestSetupPortal:
    @override_settings(STAFF_ORG_SLUGS=["support"], BRAND_COMPANY_NAME="Example Co")
    def test_creates_operator_org_and_admin(self):
        out = _run("--email", "admin@example.com", "--password", "s3cure-Passw0rd", "--domain", "Example.com")

        org = Organization.objects.get(slug="support")
        assert org.name == "Example Co"
        assert org.tier == "client"
        assert org.allowed_email_domains == ["example.com"]

        admin = User.objects.get(email="admin@example.com")
        assert admin.role == Role.ADMIN
        assert admin.organization_id == org.id
        assert admin.is_active is True
        assert admin.is_superuser is False
        assert admin.check_password("s3cure-Passw0rd")
        assert "Created portal admin" in out

    def test_second_run_is_a_no_op(self):
        _run("--email", "admin@example.com", "--password", "s3cure-Passw0rd")
        out = _run("--email", "admin@example.com", "--no-input")

        assert Organization.objects.filter(slug="support").count() == 1
        assert User.objects.filter(email="admin@example.com").count() == 1
        assert "nothing to do" in out
        assert User.objects.get(email="admin@example.com").check_password("s3cure-Passw0rd")

    def test_promotes_existing_end_user(self):
        User.objects.create_user("lee@example.com", "old-pass-123", first_name="Lee", last_name="K")
        out = _run("--email", "lee@example.com", "--no-input")
        lee = User.objects.get(email="lee@example.com")
        assert lee.role == Role.ADMIN
        assert lee.organization.slug == "support"
        assert lee.check_password("old-pass-123")
        assert "Updated portal admin" in out

    def test_new_admin_without_password_fails_with_no_input(self):
        with pytest.raises(CommandError, match="--password"):
            _run("--email", "admin@example.com", "--no-input")
        assert not User.objects.filter(email="admin@example.com").exists()

    def test_invalid_email_fails(self):
        with pytest.raises(CommandError, match="Invalid --email"):
            _run("--email", "not-an-email", "--password", "x", "--no-input")

    def test_superuser_is_refused(self):
        User.objects.create_superuser("root@example.com", "pw-123456", first_name="R", last_name="T")
        with pytest.raises(CommandError, match="superuser"):
            _run("--email", "root@example.com", "--no-input")

    @override_settings(STAFF_ORG_SLUGS=[])
    def test_requires_staff_org_slug(self):
        with pytest.raises(CommandError, match="STAFF_ORG_SLUGS"):
            _run("--email", "admin@example.com", "--password", "x")
