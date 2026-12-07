"""Tests for the health check endpoint."""
from unittest.mock import patch

import pytest
from django.test import Client


@pytest.mark.django_db
def test_health_returns_200():
    """Health check returns 200 when DB is reachable."""
    client = Client()
    response = client.get("/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_health_returns_json():
    """Health check response has application/json content type."""
    client = Client()
    response = client.get("/health/")
    assert response["Content-Type"] == "application/json"


def test_health_returns_503_on_db_failure():
    """Health check returns 503 when DB is unreachable."""
    client = Client()
    with patch("config.health.connection") as mock_conn:
        mock_conn.cursor.side_effect = Exception("DB down")
        response = client.get("/health/")
    assert response.status_code == 503
    assert response.json() == {"status": "error"}


@pytest.mark.django_db
def test_health_no_auth_required():
    """Health check is accessible without authentication."""
    client = Client()
    response = client.get("/health/")
    assert response.status_code == 200
