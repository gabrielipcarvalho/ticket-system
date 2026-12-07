"""Integration smoke tests for fullscreen toggle scaffolding.

Browser FS API behavior is not testable in Django integration tests; these tests verify
that the markup and ARIA hooks exist for the JS controller to attach to.
"""

import pytest
from django.urls import reverse


@pytest.mark.django_db
class TestFullscreenScaffolding:
    def test_toggle_button_renders_with_aria_and_data_fullscreen(self, client, staff_user):
        """The fullscreen toggle button is present in the portal header with required ARIA + data attrs."""
        client.force_login(staff_user)
        response = client.get(reverse("staff_ticket_queue"))
        assert response.status_code == 200
        body = response.content.decode("utf-8")
        assert "data-fullscreen" in body
        assert 'aria-label="Toggle fullscreen"' in body
        # The Alpine controller name is referenced in x-data on the outer wrapper.
        assert 'x-data="fullscreenToggle"' in body

    def test_portal_shell_has_data_app_markers(self, client, staff_user):
        """portal_shell.html exposes [data-app-header] and [data-app-content] markers for fullscreen CSS."""
        client.force_login(staff_user)
        response = client.get(reverse("staff_ticket_queue"))
        body = response.content.decode("utf-8")
        assert "data-app-header" in body
        assert "data-app-content" in body
