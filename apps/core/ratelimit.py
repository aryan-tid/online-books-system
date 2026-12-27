"""Lightweight cache-backed rate limiting helpers for sensitive endpoints."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from functools import wraps
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest, HttpResponse, JsonResponse

from apps.core.http import is_ajax_request


def _get_client_ip(request: HttpRequest) -> str:
    """Resolve client IP without trusting spoofable headers unless proxy count is configured."""
    trusted_proxies = int(getattr(settings, "TRUSTED_PROXY_COUNT", 0) or 0)
    if trusted_proxies > 0:
        xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
        parts = [part.strip() for part in xff.split(",") if part.strip()]
        if parts:
            idx = max(0, len(parts) - trusted_proxies)
            return parts[idx]
    return request.META.get("REMOTE_ADDR", "unknown")


def is_rate_limited(
    request: HttpRequest,
    scope: str,
    limit: int,
    window_seconds: int,
    identifier: str = "",
) -> tuple[bool, int]:
    """Increment request counter for scope/client and return (blocked, retry_after_seconds)."""
    raw_key = f"{scope}|{_get_client_ip(request)}|{identifier.strip().lower()}"
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:32]
    bucket = int(time.time()) // window_seconds
    cache_key = f"obs:rl:{scope}:{bucket}:{digest}"
    retry_after = max(1, window_seconds - (int(time.time()) % window_seconds))

    if cache.add(cache_key, 1, timeout=window_seconds + 2):
        return False, retry_after

    try:
        count = cache.incr(cache_key)
    except ValueError:
        cache.set(cache_key, 1, timeout=window_seconds + 2)
        count = 1

    return count > limit, retry_after


def rate_limit(
    scope: str,
    limit: int,
    window_seconds: int,
    *,
    methods: tuple[str, ...] = ("POST",),
    key_fn: Callable[[HttpRequest], str] | None = None,
) -> Callable[[Callable[..., HttpResponse]], Callable[..., HttpResponse]]:
    """Decorator enforcing cache-backed rate limiting with HTTP 429 and Retry-After."""

    def decorator(view_func: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
        @wraps(view_func)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
            if request.method in methods:
                identifier = key_fn(request) if key_fn else ""
                blocked, retry_after = is_rate_limited(
                    request,
                    scope=scope,
                    limit=limit,
                    window_seconds=window_seconds,
                    identifier=identifier,
                )
                if blocked:
                    message = f"Too many requests. Please wait {retry_after} seconds and try again."
                    if is_ajax_request(request) or request.path.endswith("/suggest/"):
                        response: HttpResponse = JsonResponse({"error": message}, status=429)
                    else:
                        response = HttpResponse(message, status=429, content_type="text/plain; charset=utf-8")
                    response["Retry-After"] = str(retry_after)
                    return response
            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator
