"""Test settings. Requires a local PostgreSQL server; configure with TEST_DB_* env vars."""
import os

from .base import *  # noqa: F401,F403

DEBUG = True

SECRET_KEY = os.getenv('SECRET_KEY', 'test-secret-key-not-for-production')

ALLOWED_HOSTS = ['localhost', '127.0.0.1', 'testserver']

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.getenv('TEST_DB_NAME', 'ticket_system_test'),
        'USER': os.getenv('TEST_DB_USER', 'postgres'),
        'PASSWORD': os.getenv('TEST_DB_PASSWORD', ''),
        'HOST': os.getenv('TEST_DB_HOST', 'localhost'),
        'PORT': os.getenv('TEST_DB_PORT', '5432'),
        # Django creates its own `test_<NAME>` database from this connection.
    }
}

EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

STORAGE_BACKEND = 'local'
SUPABASE_URL = ''
SUPABASE_SERVICE_ROLE = ''
SUPABASE_BUCKET = 'ticket-attachments'

SITE_URL = 'http://localhost:8000'

AI_TRIAGE_ENABLED = False

# Fixed org slugs that match the fixtures in conftest.py
STAFF_ORG_SLUGS = ['support']
SERVICE_LINE_ORG_SLUGS = ['acme']

# Deterministic brand values for tests (independent of the developer's environment)
BRAND_SITE_NAME = 'Support Portal'
BRAND_COMPANY_NAME = 'Example Co'
BRAND_PRODUCT_NAME = 'Example App'
BRAND_SUPPORT_EMAIL = 'support@example.com'
DEFAULT_FROM_EMAIL = 'Support Portal <noreply@example.com>'
STAFF_NOTIFICATION_EMAIL = 'tickets@example.com'
TRIAGE_NOTIFICATION_EMAILS = []
STACKTRACE_ALLOWED_EMAILS = []
