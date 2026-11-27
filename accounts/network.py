"""Trusted-proxy-aware client address lookup.

The address used for throttling and audit must be the *real* client. Behind a
reverse proxy ``REMOTE_ADDR`` is the proxy itself (every user would then share
one throttle key), while the leftmost ``X-Forwarded-For`` entry is supplied by
the client and can be forged. The correct value is the entry added by the
outermost trusted proxy, i.e. counting ``TRUSTED_PROXY_COUNT`` hops from the
*right* of the header.
"""
import ipaddress
from django.conf import settings


def _valid(value):
    try:
        return str(ipaddress.ip_address((value or "").strip()))
    except ValueError:
        return None


def client_ip(request):
    """Return the client's IP string, or "unknown" when it cannot be determined."""
    remote = _valid(request.META.get("REMOTE_ADDR")) if request is not None else None
    hops = int(getattr(settings, "TRUSTED_PROXY_COUNT", 0) or 0)
    if request is not None and hops > 0:
        parts = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        if len(parts) >= hops:
            candidate = _valid(parts[-hops])
            if candidate:
                return candidate
    return remote or "unknown"
