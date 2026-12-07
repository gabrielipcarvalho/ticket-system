import pytest
from django.test import RequestFactory

from tickets.context_processors import new_ticket_url


@pytest.mark.django_db
class TestNewTicketUrlContextProcessor:
    def test_service_line_org_user_gets_service_line_url(self, acme_user):
        factory = RequestFactory()
        request = factory.get("/")
        request.user = acme_user
        result = new_ticket_url(request)
        assert result["new_ticket_url"] == "/tickets/new/service-line/"

    def test_non_service_line_user_gets_default_url(self, user):
        factory = RequestFactory()
        request = factory.get("/")
        request.user = user
        result = new_ticket_url(request)
        assert result["new_ticket_url"] == "/tickets/new/"

    def test_anonymous_user_gets_default_url(self):
        from django.contrib.auth.models import AnonymousUser

        factory = RequestFactory()
        request = factory.get("/")
        request.user = AnonymousUser()
        result = new_ticket_url(request)
        assert result["new_ticket_url"] == "/tickets/new/"

    def test_unlinked_user_gets_default_url(self, unlinked_user):
        factory = RequestFactory()
        request = factory.get("/")
        request.user = unlinked_user
        result = new_ticket_url(request)
        assert result["new_ticket_url"] == "/tickets/new/"

    def test_staff_user_gets_is_staff_role_true(self, staff_user):
        factory = RequestFactory()
        request = factory.get("/")
        request.user = staff_user
        result = new_ticket_url(request)
        assert result["is_staff_role"] is True

    def test_end_user_gets_is_staff_role_false(self, user):
        factory = RequestFactory()
        request = factory.get("/")
        request.user = user
        result = new_ticket_url(request)
        assert result["is_staff_role"] is False
