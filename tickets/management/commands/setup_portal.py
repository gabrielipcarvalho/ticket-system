"""
Management command: bootstrap a fresh installation.

Creates (idempotently) the operator organization — the org whose members work the
support queue, slug = first entry of STAFF_ORG_SLUGS — and a portal admin user in it.

    uv run python manage.py setup_portal --email admin@example.com
    uv run python manage.py setup_portal --email admin@example.com --password '...' \
        --domain example.com --no-input

Superusers (created with `createsuperuser`) can only use the Django admin at /admin/;
they are blocked from the portal. The portal admin created here is a separate account.
"""

import getpass

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

from tickets.constants.organization_tiers import OrganizationTier
from tickets.repos import organizations_repo, users_repo


class Command(BaseCommand):
    help = "Create the operator organization and a portal admin user (safe to re-run)."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True, help="Portal admin email address.")
        parser.add_argument(
            "--password",
            help="Portal admin password. Prompted for when omitted (unless --no-input).",
        )
        parser.add_argument("--first-name", default="Portal", help="Default: Portal")
        parser.add_argument("--last-name", default="Admin", help="Default: Admin")
        parser.add_argument(
            "--org-name",
            default=None,
            help="Operator org display name. Default: BRAND_COMPANY_NAME.",
        )
        parser.add_argument(
            "--domain",
            action="append",
            default=[],
            help="Email domain whose users may sign up to the operator org and become staff "
            "(repeatable), e.g. --domain example.com",
        )
        parser.add_argument(
            "--no-input",
            action="store_true",
            help="Never prompt. Fails if a new admin has no --password.",
        )

    def handle(self, *args, **options):
        if not settings.STAFF_ORG_SLUGS:
            raise CommandError("STAFF_ORG_SLUGS is empty — set at least one operator org slug.")

        email = options["email"].strip()
        try:
            validate_email(email)
        except ValidationError as exc:
            raise CommandError(f"Invalid --email: {email}") from exc

        slug = settings.STAFF_ORG_SLUGS[0]
        org, org_created = organizations_repo.get_or_create_organization(
            slug=slug,
            name=options["org_name"] or settings.BRAND_COMPANY_NAME,
            tier=OrganizationTier.CLIENT,
            allowed_email_domains=[d.strip().lower() for d in options["domain"] if d.strip()],
        )
        verb = "Created" if org_created else "Found"
        self.stdout.write(f"{verb} operator organization '{org.name}' (slug: {slug}).")

        password = options["password"]
        existing = users_repo.get_user_by_email(email)
        if password is None and existing is None:
            if options["no_input"]:
                raise CommandError("A new admin needs --password when --no-input is used.")
            password = self._prompt_password()

        try:
            user, changed = users_repo.upsert_portal_admin(
                email=email,
                organization_id=org.id,
                password=password,
                first_name=options["first_name"],
                last_name=options["last_name"],
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        if existing is None:
            self.stdout.write(self.style.SUCCESS(f"Created portal admin {user.email}."))
        elif changed:
            self.stdout.write(self.style.SUCCESS(f"Updated portal admin {user.email}."))
        else:
            self.stdout.write(f"Portal admin {user.email} already set up — nothing to do.")

    def _prompt_password(self) -> str:
        for _ in range(3):
            first = getpass.getpass("Password: ")
            if first and first == getpass.getpass("Password (again): "):
                return first
            self.stderr.write("Passwords were empty or did not match.")
        raise CommandError("No password set.")
