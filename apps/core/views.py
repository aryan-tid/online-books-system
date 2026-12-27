"""Thin HTTP controllers for live state revalidation and sanitized CSP violation reporting."""

from __future__ import annotations

import json
import logging
from urllib.parse import urlsplit

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.core.ratelimit import rate_limit
from apps.dashboard.models import Notification
from apps.orders.context_processors import cart_badge
from apps.reading.models import Wishlist

security_logger = logging.getLogger("obs.security")
MAX_CSP_REPORT_BYTES = 16384


def _strip_url_query(raw_url: str) -> str:
    """Drop query strings and fragments so reports never log tokens or PII."""
    parts = urlsplit(str(raw_url or ""))
    if not parts.scheme and not parts.netloc:
        return parts.path[:120]
    return f"{parts.scheme}://{parts.netloc}{parts.path}"[:160]


def state_view(request: HttpRequest) -> JsonResponse:
    """Return fresh cart, wishlist, and notification state JSON for bfcache pageshow revalidation."""
    cart_data = cart_badge(request)
    is_auth = bool(request.user.is_authenticated)
    wishlisted_ids = (
        list(Wishlist.objects.filter(user=request.user).values_list("book_id", flat=True))
        if is_auth
        else []
    )
    unread_notifications = (
        Notification.objects.filter(user=request.user, is_read=False).count()
        if is_auth
        else 0
    )
    return JsonResponse(
        {
            "authenticated": is_auth,
            "cart_item_count": cart_data["cart_item_count"],
            "cart_items_by_book": {str(k): v for k, v in cart_data["cart_items_by_book"].items()},
            "wishlisted_ids": wishlisted_ids,
            "unread_notification_count": unread_notifications,
        }
    )


@csrf_exempt
@require_POST
@rate_limit("csp_report", limit=120, window_seconds=60)
def csp_report_view(request: HttpRequest) -> HttpResponse:
    """Ingest CSP violation reports (legacy and Reporting API) with PII stripping."""
    if len(request.body or b"") > MAX_CSP_REPORT_BYTES:
        return HttpResponse(status=413)
    try:
        payload = json.loads((request.body or b"{}").decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return HttpResponse(status=400)
    reports = payload if isinstance(payload, list) else [payload.get("csp-report", payload)]
    for item in reports[:5]:
        body = item.get("body", item) if isinstance(item, dict) else {}
        if isinstance(body, dict):
            security_logger.warning(
                "CSP violation directive=%s blocked=%s doc=%s sample=%r",
                body.get("effective-directive") or body.get("effectiveDirective") or "",
                _strip_url_query(body.get("blocked-uri") or body.get("blockedURL") or ""),
                _strip_url_query(body.get("document-uri") or body.get("documentURL") or ""),
                str(body.get("script-sample") or body.get("sample") or "")[:40],
            )
    return HttpResponse(status=204)
