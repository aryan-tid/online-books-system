"""HTTP Cache-Control, security headers, and Fetch Metadata middleware."""

from __future__ import annotations

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.utils.cache import patch_vary_headers


class NoStoreDynamicPagesMiddleware:
    """Prevent caching on transactional/account routes while preserving bfcache on public catalogue."""

    SENSITIVE_PREFIXES = (
        "/orders/",
        "/library/",
        "/accounts/",
        "/admin/",
        "/manage/",
        "/dashboard/",
        "/core/",
    )

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        path = request.path or ""
        static_url = getattr(settings, "STATIC_URL", "/static/")
        media_url = getattr(settings, "MEDIA_URL", "/media/")
        if path.startswith(static_url) or path.startswith(media_url):
            return response

        if path.startswith(self.SENSITIVE_PREFIXES):
            response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response["Pragma"] = "no-cache"
            response["Expires"] = "0"
        elif request.user.is_authenticated:
            response["Cache-Control"] = "private, no-cache"
        return response


class SecurityHeadersMiddleware:
    """Apply modern Permissions-Policy, CORP, and Reporting-Endpoints response headers."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        path = request.path or ""
        static_url = getattr(settings, "STATIC_URL", "/static/")
        media_url = getattr(settings, "MEDIA_URL", "/media/")
        is_asset = path.startswith(static_url) or path.startswith(media_url)

        if path.startswith(("/accounts/password/reset/", "/accounts/email/confirm/", "/accounts/login/")):
            # Links and login return paths can contain one-time credentials.
            response["Referrer-Policy"] = "strict-origin"

        if "Permissions-Policy" not in response and not is_asset:
            response["Permissions-Policy"] = getattr(
                settings,
                "PERMISSIONS_POLICY",
                "camera=(), geolocation=(), microphone=(), payment=(), usb=()",
            )

        if "Cross-Origin-Resource-Policy" not in response:
            response["Cross-Origin-Resource-Policy"] = "same-origin"

        if "Reporting-Endpoints" not in response and not is_asset:
            report_url = request.build_absolute_uri(reverse("core:csp_report"))
            response["Reporting-Endpoints"] = f'csp-endpoint="{report_url}"'

        return response


class FetchMetadataMiddleware:
    """Resource isolation policy blocking unexpected cross-site non-navigational requests."""

    EXEMPT_PATHS = ("/core/csp-report/",)

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.path in self.EXEMPT_PATHS:
            return self.get_response(request)

        site = request.META.get("HTTP_SEC_FETCH_SITE", "").strip().lower()
        mode = request.META.get("HTTP_SEC_FETCH_MODE", "").strip().lower()
        dest = request.META.get("HTTP_SEC_FETCH_DEST", "").strip().lower()

        if site and site not in {"same-origin", "same-site", "none"}:
            is_safe_navigation = (
                site == "cross-site"
                and mode == "navigate"
                and request.method == "GET"
                and dest not in {"object", "embed"}
            )
            if not is_safe_navigation:
                resp = HttpResponse("Cross-site request blocked.", status=403)
                patch_vary_headers(resp, ("Sec-Fetch-Dest", "Sec-Fetch-Mode", "Sec-Fetch-Site"))
                return resp

        response = self.get_response(request)
        patch_vary_headers(response, ("Sec-Fetch-Dest", "Sec-Fetch-Mode", "Sec-Fetch-Site"))
        return response
