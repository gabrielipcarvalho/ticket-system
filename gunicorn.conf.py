"""Gunicorn configuration for production.

Run from the project root:  uv run gunicorn -c gunicorn.conf.py
Docs: https://docs.gunicorn.org/en/stable/settings.html
"""

import os

# ─── Server Socket ───────────────────────────────────────────────────────
# Bind to localhost only — a reverse proxy (nginx, Apache, Caddy…) handles external traffic
bind = "127.0.0.1:8001"

# ─── Worker Processes ────────────────────────────────────────────────────
# Conservative default; a common rule of thumb is (2 × CPU cores) + 1
workers = 2
worker_class = "sync"
timeout = 120
keepalive = 5
graceful_timeout = 30

# ─── Memory Management ─────────────────────────────────────────────────
# Recycle workers after N requests to keep memory bounded. Python rarely returns
# freed memory to the OS, so long-lived workers grow over days; recycling matters
# on memory-capped hosts.
max_requests = 500
max_requests_jitter = 50

# ─── Process Naming ──────────────────────────────────────────────────────
proc_name = "gunicorn-support"
pidfile = "gunicorn.pid"

# ─── Logging ─────────────────────────────────────────────────────────────
accesslog = "logs/gunicorn_access.log"
errorlog = "logs/gunicorn_error.log"
loglevel = os.getenv("GUNICORN_LOG_LEVEL", "info")
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(D)s'

# ─── Application ─────────────────────────────────────────────────────────
wsgi_app = "config.wsgi:application"

raw_env = [
    "DJANGO_ENV=production",
]

# ─── Security ────────────────────────────────────────────────────────────
limit_request_line = 8190
limit_request_fields = 100
limit_request_field_size = 8190

# ─── Server Mechanics ────────────────────────────────────────────────────
# Run in the foreground and let a process manager (systemd, supervisor, …) supervise it.
daemon = False
preload_app = True
