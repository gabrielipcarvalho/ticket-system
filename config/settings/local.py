"""Development settings. Reads `.env.local` at the project root."""
import os
from pathlib import Path

from dotenv import load_dotenv

# Load the env file BEFORE importing base, so BRAND_* and other env-driven
# defaults in base.py see the values from .env.local.
load_dotenv(Path(__file__).resolve().parent.parent.parent / '.env.local')

from .base import *  # noqa: E402,F401,F403

DEBUG = True

SECRET_KEY = os.getenv('SECRET_KEY')

ALLOWED_HOSTS = [h.strip() for h in os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if h.strip()]

# PostgreSQL (local, Supabase or any other host)
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.getenv('DB_NAME'),
        'USER': os.getenv('DB_USER'),
        'PASSWORD': os.getenv('DB_PASSWORD'),
        'HOST': os.getenv('DB_HOST', 'localhost'),
        'PORT': os.getenv('DB_PORT', '5432'),
    }
}

# Emails are printed to the console in development
EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

# Attachments: 'local' (files under MEDIA_ROOT) or 'supabase'
STORAGE_BACKEND = os.getenv('STORAGE_BACKEND', 'local')
SUPABASE_URL = os.getenv('SUPABASE_URL', '')
SUPABASE_SERVICE_ROLE = os.getenv('SUPABASE_SERVICE_ROLE_KEY', '')
SUPABASE_BUCKET = os.getenv('SUPABASE_BUCKET', 'ticket-attachments')

# AI triage is enabled only when an API key is configured
_ai_key = os.getenv('AI_TRIAGE_API_KEY', '')
if _ai_key:
    AI_TRIAGE_ENABLED = True
    AI_TRIAGE_API_KEY = _ai_key
