"""Fail-fast checks for unsafe production configuration (audit finding F-21)."""
from django.core.exceptions import ImproperlyConfigured

MIN_SECRET_KEY_LENGTH = 50
KNOWN_PLACEHOLDER_KEYS = {
    "replace-this-with-a-long-random-secret",
    "development-only-insecure-key-do-not-deploy",
}


def validate_production_settings(*, debug, secret_key, redis_url, allow_local_cache=False):
    """Raise ImproperlyConfigured when DEBUG is off but the configuration is unsafe.

    * ``SECRET_KEY`` must be a real, long value (signs sessions, CSRF and reset links).
    * A shared cache (Redis) is required: login/reset throttling counters live in the
      cache, and a per-process memory cache gives each gunicorn worker its own counters
      and loses them on restart. Set ``ALLOW_LOCAL_CACHE=True`` only for a deliberate
      single-process deployment.
    """
    if debug:
        return
    if secret_key in KNOWN_PLACEHOLDER_KEYS:
        raise ImproperlyConfigured("Replace the example SECRET_KEY before running with DEBUG=False.")
    if len(secret_key) < MIN_SECRET_KEY_LENGTH:
        raise ImproperlyConfigured(
            f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters when DEBUG=False "
            "(generate one with django.core.management.utils.get_random_secret_key())."
        )
    if not redis_url and not allow_local_cache:
        raise ImproperlyConfigured(
            "Set REDIS_URL so login and password-reset throttling use a shared cache when DEBUG=False "
            "(or set ALLOW_LOCAL_CACHE=True for a deliberate single-process deployment)."
        )
