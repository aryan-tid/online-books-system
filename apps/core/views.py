"""Thin HTTP controllers for state revalidation and CSP reports."""

import json
import logging
import re

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.template.loader import render_to_string
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.core.ratelimit import rate_limit
from apps.core.selectors import browser_identity, get_wishlist_ids, parse_visible_book_ids
from apps.dashboard.context_processors import notification_bell
from apps.orders.selectors import get_cart_badge

security_logger = logging.getLogger("obs.security")
MAX_CSP_REPORT_BYTES = 16384


def state_view(request: HttpRequest) -> JsonResponse:
    """Return fresh cart, wishlist, and notification state (optionally scoped by book_ids)."""
    book_ids = parse_visible_book_ids(request.GET.get("book_ids"))
    cart_data = (
        get_cart_badge(request.user, book_ids=book_ids)
        if request.user.is_authenticated
        else {"cart_item_count": 0, "cart_items_by_book": {}}
    )
    bell = notification_bell(request)
    bell_html = ""
    if request.user.is_authenticated:
        # Supply only bell data, avoiding a second pass through global context processors.
        context = {**bell, "request": request, "csrf_token": get_token(request)}
        bell_html = render_to_string("components/_notification_bell.html", context)
    return JsonResponse({
        **browser_identity(request),
        "authenticated": request.user.is_authenticated,
        "bell": bell_html,
        "cart_item_count": cart_data["cart_item_count"],
        "cart_items_by_book": {str(k): v for k, v in cart_data["cart_items_by_book"].items()},
        "wishlisted_ids": get_wishlist_ids(request.user, book_ids=book_ids),
        "unread_notification_count": bell["unread_notification_count"],
    })


def _directives(raw):
    payload = json.loads(raw.decode("utf-8"))
    reports = payload if isinstance(payload, list) else [payload]
    if not reports:
        raise ValueError
    for item in reports[:5]:
        if not isinstance(item, dict):
            raise ValueError
        body = item.get("body", item.get("csp-report", item))
        if not isinstance(body, dict):
            raise ValueError
        for field in ("blocked-uri", "blockedURL", "document-uri", "documentURL", "script-sample", "sample"):
            if field in body and not isinstance(body[field], str):
                raise ValueError
        directive = body.get("effective-directive") or body.get("effectiveDirective")
        if not isinstance(directive, str) or not re.fullmatch("[a-z0-9-]{1,64}", directive):
            raise ValueError
        yield directive


@csrf_exempt
@require_POST
@rate_limit("csp_report", limit=120, window_seconds=60)
def csp_report_view(request: HttpRequest) -> HttpResponse:
    """Accept both report formats. Never log URLs, samples or arbitrary JSON."""
    if request.content_type not in {"application/csp-report", "application/reports+json", "application/json"}:
        return HttpResponse(status=415)
    raw = request.read(MAX_CSP_REPORT_BYTES + 1)
    if len(raw) > MAX_CSP_REPORT_BYTES:
        return HttpResponse(status=413)
    try:
        directives = list(_directives(raw))
    except (ValueError, RecursionError):
        return HttpResponse(status=400)
    for directive in directives:
        security_logger.warning("CSP violation directive=%s", directive)
    return HttpResponse(status=204)


def csrf_failure(request, reason=""):
    from django.shortcuts import render

    return render(request, "403.html", status=403)
