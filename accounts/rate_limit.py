"""Small cache-backed throttling helpers for authentication endpoints."""
import hashlib
from contextlib import contextmanager
from threading import Lock

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django_redis import get_redis_connection
from redis.exceptions import RedisError

AUTH_WINDOW_SECONDS = 15 * 60
RESET_GLOBAL_WINDOW_SECONDS = 60 * 60

# Login: failures per (client address, account) and per client address across all accounts.
LOGIN_ACCOUNT_LIMIT = 5
LOGIN_IP_LIMIT = 20
# Password reset: requests per (client address, email), per client address, and platform-wide per hour.
RESET_EMAIL_LIMIT = 3
RESET_IP_LIMIT = 10
RESET_GLOBAL_LIMIT = 300


def _key(prefix, *parts):
    raw = ":".join(str(part or "").strip().lower() for part in parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return f"bizsuite:auth:{prefix}:{digest}"


_mutex = Lock()
_ADMIT = """
for index, key in ipairs(KEYS) do
    if tonumber(redis.call('get', key) or 0) >= tonumber(ARGV[2 * index - 1]) then
        return 0
    end
end
for index, key in ipairs(KEYS) do
    if redis.call('incr', key) == 1 then
        redis.call('expire', key, ARGV[2 * index])
    end
end
return 1
"""
_LOGIN_SUCCEEDED = """
redis.call('del', KEYS[1])
if tonumber(redis.call('get', KEYS[2]) or 0) > 0 then
    redis.call('decr', KEYS[2])
end
"""


@contextmanager
def _cache_available():
    try:
        yield
    except (RedisError, OSError) as exc:
        raise ValidationError(
            "Sign-in and account recovery are temporarily unavailable. Please try again shortly.",
            code="throttle_unavailable",
        ) from exc


def reserve_attempt(*budgets):
    """Reserve all requested budgets together for a fixed time window."""
    with _cache_available():
        if settings.CACHES["default"]["BACKEND"] == "django_redis.cache.RedisCache":
            keys = [cache.make_key(key) for key, _, _ in budgets]
            args = [value for _, limit, ttl in budgets for value in (limit, ttl)]
            return bool(get_redis_connection().eval(_ADMIT, len(keys), *keys, *args))
        with _mutex:
            if any(cache.get(key, 0) >= limit for key, limit, _ in budgets):
                return False
            for key, _, ttl in budgets:
                if not cache.add(key, 1, timeout=ttl):
                    cache.incr(key)
            return True


def clear_successful_login(account_key, source_key):
    with _cache_available():
        if settings.CACHES["default"]["BACKEND"] == "django_redis.cache.RedisCache":
            get_redis_connection().eval(
                _LOGIN_SUCCEEDED, 2, cache.make_key(account_key), cache.make_key(source_key)
            )
            return
        with _mutex:
            cache.delete(account_key)
            if cache.get(source_key, 0) > 0:
                cache.decr(source_key)


def login_key(ip, identifier):
    return _key("login", ip, identifier)


def reset_key(ip, email):
    return _key("password-reset", ip, email)


def login_ip_key(ip):
    return _key("login-ip", ip)


def reset_ip_key(ip):
    return _key("password-reset-ip", ip)


def reset_global_key():
    return _key("password-reset-global", "all")
