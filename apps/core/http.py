"""Shared HTTP helpers for AJAX partial swaps and toast headers."""

from __future__ import annotations

from typing import Any

from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render


def get_validation_error_message(
    exc: ValidationError,
    default: str = "Please check the submitted details.",
) -> str:
    """Safely extract the first message from any Django ValidationError."""
    if getattr(exc, "messages", None):
        return str(exc.messages[0])
    return str(getattr(exc, "message", "") or default)


def is_ajax_request(request: HttpRequest) -> bool:
    """Return True for XMLHttpRequest fetch calls."""
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def render_partial_response(
    request: HttpRequest,
    template_name: str,
    context: dict[str, Any],
    *,
    toast: str = "",
    variant: str = "success",
    status: int = 200,
) -> HttpResponse:
    """Render an HTML partial with optional X-Toast-Message headers for core.js."""
    response = render(request, template_name, context, status=status)
    if toast:
        response["X-Toast-Message"] = toast
        response["X-Toast-Variant"] = variant
    return response
