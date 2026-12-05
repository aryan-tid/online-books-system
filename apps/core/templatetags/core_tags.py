"""Core template tags for single-use idempotency form tokens."""

from __future__ import annotations

from django import template
from django.utils.html import format_html

from apps.core.idempotency import issue_submission_token

register = template.Library()


@register.simple_tag(takes_context=True)
def idempotency_token(context: dict) -> str:
    """Render a hidden single-use submission_token input for the active request."""
    request = context.get("request")
    if request is None:
        return ""
    token = issue_submission_token(request)
    return format_html('<input type="hidden" name="submission_token" value="{}">', token)
