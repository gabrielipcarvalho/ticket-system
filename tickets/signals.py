import logging

from django.db import connections
from django.db.models.signals import post_migrate
from django.dispatch import receiver

logger = logging.getLogger(__name__)


_RLS_DISABLED_QUERY = """
SELECT relname
FROM pg_class
WHERE relnamespace = 'public'::regnamespace
  AND relkind = 'r'
  AND relrowsecurity = false
"""


@receiver(post_migrate)
def enable_rls_on_public_tables(sender, **kwargs):
    """Auto-enable RLS on any `public` table that lacks it.

    Supabase exposes `public` via PostgREST to the anon/authenticated roles.
    Without RLS, every new Django model is readable + writable via the project's
    anon key. Django itself bypasses RLS (connects as `postgres`), so flipping
    RLS on with no policies is a safe deny-all-from-API stance.
    """
    using = kwargs.get("using", "default")
    connection = connections[using]
    if connection.vendor != "postgresql":
        return

    with connection.cursor() as cursor:
        cursor.execute(_RLS_DISABLED_QUERY)
        tables = [row[0] for row in cursor.fetchall()]

        for table in tables:
            try:
                cursor.execute(
                    f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY'
                )
                logger.info("Enabled RLS on public.%s", table)
            except Exception:
                logger.warning(
                    "Failed to enable RLS on public.%s — leaving as-is",
                    table,
                    exc_info=True,
                )
