"""Health check endpoint for monitoring."""
import logging

from django.db import connection
from django.http import JsonResponse

logger = logging.getLogger(__name__)


def health_check(request):
    """Return 200 if DB is reachable, 503 otherwise."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return JsonResponse({"status": "ok"})
    except Exception:
        logger.exception("Health check failed")
        return JsonResponse({"status": "error"}, status=503)
