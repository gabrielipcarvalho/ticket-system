import logging
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.http import Http404, HttpResponseForbidden
from django.contrib.auth.views import PasswordResetView
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST
from django_ratelimit.decorators import ratelimit

from accounts.constants.roles import STAFF_ROLES, Role
from accounts.forms import LoginForm, SignupForm
from config.branding import get_brand_context
from tickets.models import Organization
from tickets.repos import organizations_repo
from tickets.repos import users_repo as admin_users_repo
from tickets.repos.errors import NotFoundError

User = get_user_model()
logger = logging.getLogger(__name__)


@ratelimit(key="ip", rate="5/m", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)
    if request.method == "POST":
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            logger.info("User logged in: %s", user.email)
            next_url = request.POST.get("next", "")
            if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                next_url = settings.LOGIN_REDIRECT_URL
            return redirect(next_url)
        else:
            logger.info("Failed login attempt for: %s", request.POST.get("username", ""))
    else:
        form = LoginForm()
    return render(request, "accounts/login.html", {"form": form, "next": request.GET.get("next", "")})


@require_POST
def logout_view(request):
    logger.info("User logged out: %s", request.user.email)
    logout(request)
    messages.info(request, "You have been signed out.")
    return redirect("landing")


@require_http_methods(["GET"])
def pending_approval_view(request):
    workspace = request.GET.get("workspace", "")
    return render(request, "accounts/pending.html", {"workspace": workspace})


@login_required
@require_http_methods(["GET"])
def profile_view(request):
    return render(request, "accounts/profile.html")


@ratelimit(key="ip", rate="10/m", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def workspace_entry_view(request):
    """Enter workspace slug to find your organization."""
    if request.method == "POST":
        slug = request.POST.get("slug", "").strip().lower()
        if not slug:
            return render(request, "workspace/entry.html", {"error": "Please enter a workspace name."})
        try:
            Organization.objects.get(slug=slug, is_active=True)
        except Organization.DoesNotExist:
            return render(request, "workspace/entry.html", {
                "error": "Workspace not found. Check the name and try again.",
                "slug": slug,
            })
        return redirect("workspace_hub", slug=slug)
    return render(request, "workspace/entry.html")


@require_http_methods(["GET"])
def workspace_hub_view(request, slug):
    """Workspace landing -- show login/signup options with org branding."""
    try:
        org = Organization.objects.get(slug=slug, is_active=True)
    except Organization.DoesNotExist:
        raise Http404
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)
    return render(request, "workspace/hub.html", {"org": org, "slug": slug})


@ratelimit(key="ip", rate="5/m", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def workspace_login_view(request, slug):
    """Login scoped to a workspace (branding only -- auth is global)."""
    try:
        org = Organization.objects.get(slug=slug, is_active=True)
    except Organization.DoesNotExist:
        raise Http404
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)
    if request.method == "POST":
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            # Verify user belongs to this workspace's organization
            if user.organization_id != org.id:
                logger.warning(
                    "User %s tried to login via workspace %s but belongs to org %s",
                    user.email, slug, user.organization_id,
                )
                form.add_error(None, "This account is not associated with this workspace.")
            else:
                login(request, user)
                logger.info("User logged in via workspace %s: %s", slug, user.email)
                next_url = request.POST.get("next", "")
                if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                    next_url = settings.LOGIN_REDIRECT_URL
                return redirect(next_url)
        else:
            logger.info("Failed login attempt via workspace %s for: %s", slug, request.POST.get("username", ""))
    else:
        form = LoginForm()
    return render(request, "workspace/login.html", {
        "form": form, "org": org, "slug": slug,
        "next": request.GET.get("next", ""),
    })


@ratelimit(key="ip", rate="3/m", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def workspace_signup_view(request, slug):
    """Signup scoped to a workspace -- auto-joins the org."""
    try:
        org = Organization.objects.get(slug=slug, is_active=True)
    except Organization.DoesNotExist:
        raise Http404
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)
    if request.method == "POST":
        form = SignupForm(request.POST)
        if form.is_valid():
            # Domain trust check (before creating user)
            email = form.cleaned_data["email"]
            domain = email.rsplit("@", 1)[1].lower()
            allowed = [d.lower() for d in org.allowed_email_domains] if org.allowed_email_domains else []
            domain_trusted = bool(allowed and domain in allowed)

            # Determine fields upfront, then single create_user call
            role = "staff" if (domain_trusted and org.slug in settings.STAFF_ORG_SLUGS) else "end_user"
            try:
                user = User.objects.create_user(
                    email=email,
                    password=form.cleaned_data["password1"],
                    first_name=form.cleaned_data["first_name"],
                    last_name=form.cleaned_data["last_name"],
                    organization=org,
                    is_active=domain_trusted,
                    role=role,
                )
            except IntegrityError:
                form.add_error("email", "An account with this email already exists.")
                return render(request, "workspace/signup.html", {"form": form, "org": org, "slug": slug})

            if domain_trusted:
                login(request, user, backend="accounts.backends.EagerOrganizationBackend")
                logger.info("New user signed up via workspace %s (trust=match): %s", slug, user.email)
                return redirect(settings.LOGIN_REDIRECT_URL)
            else:
                logger.info("New user signed up via workspace %s (trust=mismatch): %s", slug, user.email)
                return redirect(f"{reverse('pending_approval')}?workspace={slug}")
    else:
        form = SignupForm()
    return render(request, "workspace/signup.html", {"form": form, "org": org, "slug": slug})


# ─────────────────────────────────────────────────────────────────────
# Password Reset
# ─────────────────────────────────────────────────────────────────────


class BrandedPasswordResetView(PasswordResetView):
    """Password reset whose emails get the configured brand (computed per request)."""

    def form_valid(self, form):
        self.extra_email_context = {"brand": get_brand_context()}
        return super().form_valid(form)


_django_password_reset = BrandedPasswordResetView.as_view(
    template_name="accounts/password_reset.html",
    email_template_name="emails/password_reset.txt",
    html_email_template_name="emails/password_reset.html",
    subject_template_name="emails/password_reset_subject.txt",
    success_url=reverse_lazy("password_reset_done"),
)


@ratelimit(key="ip", rate="5/m", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def password_reset_view(request):
    """Password reset request — enter email to receive a reset link."""
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)
    return _django_password_reset(request)


# ─────────────────────────────────────────────────────────────────────
# Admin Portal: Pending Users
# ─────────────────────────────────────────────────────────────────────


@login_required
@require_http_methods(["GET"])
def pending_users_view(request):
    """Staff-only page listing users awaiting approval."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    pending = admin_users_repo.list_pending_users()
    return render(request, "admin/pending_users.html", {"pending_users": pending})


@login_required
@require_POST
def approve_user_view(request, user_id):
    """Approve a pending user (staff-only)."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        admin_users_repo.approve_user(user_id)
    except NotFoundError:
        raise Http404
    messages.success(request, "User approved successfully.")
    return redirect("pending_users")


@login_required
@require_POST
def reject_user_view(request, user_id):
    """Reject (delete) a pending user (staff-only)."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()
    try:
        admin_users_repo.reject_user(user_id)
    except ValueError:
        messages.error(request, "Cannot reject — user has existing tickets. Deactivate instead.")
        return redirect("pending_users")
    except NotFoundError:
        raise Http404
    messages.success(request, "User rejected and removed.")
    return redirect("pending_users")


# ─────────────────────────────────────────────────────────────────────
# Admin Portal: User Management
# ─────────────────────────────────────────────────────────────────────


@login_required
@require_http_methods(["GET"])
def user_list_view(request):
    """Staff-only paginated user list with search and filters."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()

    page = request.GET.get("page", "1")
    try:
        page = max(1, int(page))
    except (ValueError, TypeError):
        page = 1

    search = request.GET.get("q", "").strip() or None
    org_filter = request.GET.get("organization", "").strip() or None
    role_filter = request.GET.get("role", "").strip() or None
    active_filter = request.GET.get("is_active", "").strip()
    ordering = request.GET.get("ordering", "-created_at").strip()

    # Validate filter values
    valid_roles = {r.value for r in Role}
    if role_filter and role_filter not in valid_roles:
        role_filter = None

    is_active = None
    if active_filter == "true":
        is_active = True
    elif active_filter == "false":
        is_active = False

    organization_id = None
    if org_filter:
        try:
            organization_id = UUID(org_filter)
        except ValueError:
            pass

    users, total, current_page, total_pages = admin_users_repo.list_all_users(
        page=page,
        search=search,
        organization_id=organization_id,
        role=role_filter,
        is_active=is_active,
        ordering=ordering,
    )

    orgs = organizations_repo.list_organizations()

    return render(request, "admin/user_list.html", {
        "users": users,
        "total": total,
        "current_page": current_page,
        "total_pages": total_pages,
        "has_previous": current_page > 1,
        "has_next": current_page < total_pages,
        "previous_page": current_page - 1,
        "next_page": current_page + 1,
        "search": search or "",
        "org_filter": org_filter or "",
        "role_filter": role_filter or "",
        "active_filter": active_filter,
        "ordering": ordering,
        "organizations": orgs,
        "roles": Role.choices,
    })


@login_required
@require_http_methods(["GET", "POST"])
def user_edit_view(request, user_id):
    """Staff-only user edit form."""
    if request.user.role not in STAFF_ROLES:
        return HttpResponseForbidden()

    try:
        target_user = admin_users_repo.get_user(user_id)
    except NotFoundError:
        raise Http404
    if target_user.is_superuser:
        raise Http404

    if request.method == "POST":
        new_role = request.POST.get("role", target_user.role)
        new_is_org_admin = request.POST.get("is_org_admin") == "on"
        new_is_active = request.POST.get("is_active") == "on"

        # Validate role
        valid_roles = {r.value for r in Role}
        if new_role not in valid_roles:
            new_role = target_user.role

        # Self-edit guard: prevent downgrading own role or removing own org admin
        if user_id == request.user.id:
            staff_role_values = {r.value for r in STAFF_ROLES}
            if new_role not in staff_role_values and target_user.role in staff_role_values:
                messages.error(request, "You cannot downgrade your own role.")
                return redirect("staff_user_edit", user_id=user_id)
            if target_user.is_org_admin and not new_is_org_admin:
                messages.error(request, "You cannot remove your own org admin status.")
                return redirect("staff_user_edit", user_id=user_id)

        admin_users_repo.update_user_fields(
            user_id, role=new_role, is_org_admin=new_is_org_admin, is_active=new_is_active
        )
        messages.success(request, "User updated successfully.")
        return redirect("staff_user_list")

    return render(request, "admin/user_edit.html", {
        "target_user": target_user,
        "roles": Role.choices,
    })


# ─────────────────────────────────────────────────────────────────────
# Admin Portal: Team Management (Org Admin)
# ─────────────────────────────────────────────────────────────────────


@login_required
@require_http_methods(["GET", "POST"])
def team_management_view(request):
    """Org-admin page to manage users within their organization."""
    if not request.user.is_org_admin or not request.user.organization_id:
        return HttpResponseForbidden()

    org_id = request.user.organization_id

    if request.method == "POST":
        action = request.POST.get("action", "")
        target_id_str = request.POST.get("user_id", "")
        try:
            target_id = UUID(target_id_str)
        except ValueError:
            messages.error(request, "Invalid user.")
            return redirect("team_management")

        # Self-toggle guard
        if target_id == request.user.id and action == "toggle_admin":
            messages.error(request, "You cannot change your own admin status.")
            return redirect("team_management")

        try:
            if action == "toggle_admin":
                current_value = request.POST.get("current_value") == "true"
                admin_users_repo.toggle_org_admin(target_id, org_id, not current_value)
                messages.success(request, "Admin status updated.")
            elif action == "toggle_active":
                current_value = request.POST.get("current_value") == "true"
                admin_users_repo.toggle_user_active(target_id, org_id, not current_value)
                messages.success(request, "User status updated.")
            else:
                messages.error(request, "Unknown action.")
        except NotFoundError:
            messages.error(request, "User not found in your organization.")

        return redirect("team_management")

    team_users = admin_users_repo.list_org_users(org_id)
    return render(request, "admin/team_management.html", {"team_users": team_users})
