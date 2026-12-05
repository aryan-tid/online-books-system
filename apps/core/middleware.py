"""HTTP Cache-Control middleware for authenticated and state-sensitive routes."""

from __future__ import annotations

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse


class NoStoreDynamicPagesMiddleware:
    """Prevent browser and bfcache caching on authenticated and transactional routes."""

    SENSITIVE_PREFIXES = ("/orders/", "/library/", "/accounts/", "/admin/", "/manage/", "/dashboard/", "/core/")

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        path = request.path or ""
        static_url = getattr(settings, "STATIC_URL", "/static/")
        media_url = getattr(settings, "MEDIA_URL", "/media/")
        if path.startswith(static_url) or path.startswith(media_url):
            return response

        user = getattr(request, "user", None)
        is_authenticated = bool(user and user.is_authenticated)
        if is_authenticated or path.startswith(self.SENSITIVE_PREFIXES):
            response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response["Pragma"] = "no-cache"
            response["Expires"] = "0"
        return response
