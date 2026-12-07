"""Security header configuration tests.

These tests load production settings directly (with a controlled environment) to verify
header values are correctly configured, without needing to run a production server.
"""

import importlib
import sys

import pytest
from django.core.exceptions import ImproperlyConfigured

_PROD_MODULE = "config.settings.production"


def _isolate_env_file(monkeypatch):
    """Keep a developer's real .env out of these tests."""
    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)


def _load_production(monkeypatch, **env):
    _isolate_env_file(monkeypatch)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    sys.modules.pop(_PROD_MODULE, None)
    return importlib.import_module(_PROD_MODULE)


@pytest.fixture
def prod(monkeypatch):
    module = _load_production(
        monkeypatch,
        SECRET_KEY="test-only-secret",
        CSRF_TRUSTED_ORIGINS="https://support.example.com, https://help.example.com",
    )
    yield module
    sys.modules.pop(_PROD_MODULE, None)


class TestProductionSecurityHeaders:
    """Verify production settings contain the expected security headers."""

    def test_hsts_seconds(self, prod):
        assert prod.SECURE_HSTS_SECONDS == 3600

    def test_hsts_include_subdomains(self, prod):
        assert prod.SECURE_HSTS_INCLUDE_SUBDOMAINS is True

    def test_content_type_nosniff(self, prod):
        assert prod.SECURE_CONTENT_TYPE_NOSNIFF is True

    def test_referrer_policy(self, prod):
        assert prod.SECURE_REFERRER_POLICY == "strict-origin-when-cross-origin"

    def test_csrf_trusted_origins_from_env(self, prod):
        assert prod.CSRF_TRUSTED_ORIGINS == [
            "https://support.example.com",
            "https://help.example.com",
        ]

    def test_x_frame_options(self, prod):
        assert prod.X_FRAME_OPTIONS == "DENY"

    def test_ssl_redirect(self, prod):
        assert prod.SECURE_SSL_REDIRECT is True

    def test_deprecated_xss_filter_removed(self, prod):
        """SECURE_BROWSER_XSS_FILTER should NOT be set in production."""
        assert not hasattr(prod, "SECURE_BROWSER_XSS_FILTER")


class TestProductionRequiresSecretKey:
    def test_missing_secret_key_raises(self, monkeypatch):
        _isolate_env_file(monkeypatch)
        monkeypatch.delenv("SECRET_KEY", raising=False)
        sys.modules.pop(_PROD_MODULE, None)
        try:
            with pytest.raises(ImproperlyConfigured, match="SECRET_KEY"):
                importlib.import_module(_PROD_MODULE)
        finally:
            sys.modules.pop(_PROD_MODULE, None)
