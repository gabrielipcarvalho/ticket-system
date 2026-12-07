"""
Custom authentication backend that eagerly loads the user's organization.

Replaces Django's default ModelBackend to add select_related("organization")
on every request, eliminating the N+1 query when views access
request.user.organization (e.g. _uses_service_lines).
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

UserModel = get_user_model()


class EagerOrganizationBackend(ModelBackend):
    """ModelBackend that pre-loads the user's organization FK."""

    def get_user(self, user_id):
        try:
            user = UserModel.objects.select_related("organization").get(pk=user_id)
        except UserModel.DoesNotExist:
            return None
        return user if self.user_can_authenticate(user) else None
