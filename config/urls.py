from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

from accounts import views as account_views
from config.health import health_check
from tickets import views as ticket_views

urlpatterns = [
    path("health/", health_check, name="health_check"),
    path("", TemplateView.as_view(
        template_name="landing.html",
        extra_context={"current_year": __import__("datetime").date.today().year},
    ), name="landing"),
    path("admin/", admin.site.urls),
    path("workspace/", account_views.workspace_entry_view, name="workspace_entry"),
    path("w/<slug:slug>/", account_views.workspace_hub_view, name="workspace_hub"),
    path("w/<slug:slug>/login/", account_views.workspace_login_view, name="workspace_login"),
    path("w/<slug:slug>/signup/", account_views.workspace_signup_view, name="workspace_signup"),
    path("accounts/", include("accounts.urls")),
    path("tickets/", include("tickets.urls")),
    # Staff admin
    path("staff/pending/", account_views.pending_users_view, name="pending_users"),
    path("staff/pending/<uuid:user_id>/approve/", account_views.approve_user_view, name="approve_user"),
    path("staff/pending/<uuid:user_id>/reject/", account_views.reject_user_view, name="reject_user"),
    path("staff/users/", account_views.user_list_view, name="staff_user_list"),
    path("staff/users/<uuid:user_id>/edit/", account_views.user_edit_view, name="staff_user_edit"),
    # Org admin
    path("settings/team/", account_views.team_management_view, name="team_management"),
    # Notifications (public, no login)
    path("notifications/unsubscribe/<uuid:token>/", ticket_views.unsubscribe_ticket_view, name="unsubscribe_ticket"),
    path("notifications/unsubscribe/global/<str:token>/", ticket_views.unsubscribe_global_view, name="unsubscribe_global"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
