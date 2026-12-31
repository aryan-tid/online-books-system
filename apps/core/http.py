"""Shared HTTP helpers for AJAX partial swaps and toast headers."""

from __future__ import annotations

import json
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
    response["X-Partial"] = "delete" if template_name.endswith("/_empty_row.html") else "replace"
    if toast:
        response["X-Toast-Message"] = toast
        response["X-Toast-Variant"] = variant
    return response


def _unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate JSON fields.")
    return data


def mutation_value(request: HttpRequest, name: str, *, form_name: str = "") -> str | int:
    """Require one scalar from a small JSON object or a form with one value per key."""
    if request.content_type == "application/json":
        try:
            raw = request.read(4097)
            if len(raw) > 4096:
                raise ValidationError("Request is too large.")
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        except (ValueError, RecursionError) as exc:
            raise ValidationError("Invalid JSON request.") from exc
        if not isinstance(data, dict) or set(data) != {name}:
            raise ValidationError(f"Expected a single {name} field.")
        value = data[name]
        if type(value) is not (int if name == "quantity" else str):
            raise ValidationError(f"Invalid {name}.")
        return value
    values = request.POST.getlist(form_name or name)
    if len(values) != 1 or not values[0].strip():
        raise ValidationError(f"Please provide a {name}.")
    return values[0].strip()
