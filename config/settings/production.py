"""Production settings. Reads `.env` at the project root; every host-specific value comes from env."""
import os
from pathlib import Path

import certifi
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

# Load the env file BEFORE importing base, so env-driven defaults in base.py see it.
load_dotenv(Path(__file__).resolve().parent.parent.parent / '.env')

from .base import *  # noqa: E402,F401,F403

# uv's standalone Python builds may not find the system CA bundle; certifi provides one.
os.environ.setdefault("SSL_CERT_FILE", certifi.where())

DEBUG = False

SECRET_KEY = os.getenv('SECRET_KEY')
if not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY must be set in production (see .env.example).")

ALLOWED_HOSTS = [h.strip() for h in os.getenv('ALLOWED_HOSTS', '').split(',') if h.strip()]
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")  # noqa: F405

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.getenv('DB_NAME'),
        'USER': os.getenv('DB_USER'),
        'PASSWORD': os.getenv('DB_PASSWORD'),
        'HOST': os.getenv('DB_HOST'),
        'PORT': os.getenv('DB_PORT', '5432'),
    }
}

# Running behind a reverse proxy that sets X-Forwarded-Proto
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
X_FRAME_OPTIONS = 'DENY'

# STATIC_ROOT is <project>/staticfiles (see base.py); MEDIA_ROOT can be set via env.

# SMTP email (any provider; for SendGrid use EMAIL_HOST=smtp.sendgrid.net, EMAIL_HOST_USER=apikey)
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = os.getenv('EMAIL_HOST', 'smtp.example.com')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587'))
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', 'true').lower() in ('1', 'true', 'yes')
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')

# Attachments: Supabase Storage by default in production
STORAGE_BACKEND = os.getenv('STORAGE_BACKEND', 'supabase')
SUPABASE_URL = os.getenv('SUPABASE_URL', '')
SUPABASE_SERVICE_ROLE = os.getenv('SUPABASE_SERVICE_ROLE_KEY', '')
SUPABASE_BUCKET = os.getenv('SUPABASE_BUCKET', 'ticket-attachments')

DJANGO_VITE = {
    "default": {
        "dev_mode": False,
        "manifest_path": Path(STATIC_ROOT) / ".vite" / "manifest.json",  # noqa: F405
    }
}

_ai_key = os.getenv('AI_TRIAGE_API_KEY', '')
if _ai_key:
    AI_TRIAGE_ENABLED = True
    AI_TRIAGE_API_KEY = _ai_key

# Security headers. HSTS starts at 1 hour; raise to 31536000 (1 year) once you have
# confirmed there is no mixed content. Do not enable preload until stable at 1 year.
SECURE_HSTS_SECONDS = int(os.getenv('SECURE_HSTS_SECONDS', '3600'))
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
# CSP is not enabled: Alpine.js requires unsafe-eval and Vite injects inline scripts.

# Rate limiting needs a cache shared by all workers: run `manage.py createcachetable` once.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "django_cache",
    }
}
