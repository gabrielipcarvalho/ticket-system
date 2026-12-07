"""Middleware keeping superuser sessions out of the support portal UI.

Superusers administer the system through the Django admin (or CLI) only.
The portal login form already refuses them, but the portal and the admin
share the session cookie — a superuser signed in at /admin/ would
otherwise be a fully authenticated portal user. This middleware blocks
every portal request from a superuser session instead.
"""

import logging

from django.conf import settings
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.urls import reverse

logger = logging.getLogger(__name__)


class SuperuserPortalBlockMiddleware:
    """Redirect authenticated superusers to the Django admin on any portal path."""

    def __init__(self, get_response):
        self.get_response = get_response
        self._exempt_prefixes: tuple[str, ...] | None = None

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and user.is_superuser:
            if not request.path.startswith(self._exempt()):
                logger.warning(
                    "Blocked superuser %s from portal path %s", user.email, request.path
                )
                if request.headers.get("HX-Request"):
                    return HttpResponseForbidden(
                        "Superuser accounts cannot use the support portal."
                    )
                return redirect(reverse("admin:index"))
        return self.get_response(request)

    def _exempt(self) -> tuple[str, ...]:
        # Resolved lazily: URLConf is not guaranteed loaded at middleware init.
        if self._exempt_prefixes is None:
            self._exempt_prefixes = (
                reverse("admin:index"),
                reverse("logout"),
                "/" + settings.STATIC_URL.lstrip("/"),
                "/" + settings.MEDIA_URL.lstrip("/"),
            )
        return self._exempt_prefixes
