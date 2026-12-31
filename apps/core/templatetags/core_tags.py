"""Core template tags for single-use idempotency form tokens."""

from __future__ import annotations

from django import template
from django.urls import reverse
from django.utils.html import format_html

from apps.core.idempotency import issue_submission_token

register = template.Library()


@register.filter
def protected_from(target, actor):
    return target.protected_from(actor)


@register.filter
def elided_page_range(page_obj):
    """Return a bounded elided page range suitable for large paginated collections."""
    return list(page_obj.paginator.get_elided_page_range(page_obj.number, on_each_side=1, on_ends=1))


@register.simple_tag(takes_context=True)
def idempotency_token(context: dict, route=None, *args) -> str:
    """Render a hidden single-use submission_token input for the active request."""
    request = context.get("request")
    if request is None:
        return ""
    action = route or request.path
    if not action.startswith("/"):
        action = reverse(action, args=args)
    token = issue_submission_token(request, action)
    return format_html('<input type="hidden" name="submission_token" value="{}">', token)
