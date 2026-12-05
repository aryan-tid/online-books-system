"""Template filters for order and cart dictionary lookups."""

from __future__ import annotations

from typing import Any

from django import template

register = template.Library()


@register.filter
def get_item(mapping: Any, key: Any) -> Any:
    """Safely fetch a key from a dictionary inside Django templates."""
    if isinstance(mapping, dict):
        return mapping.get(key)
    return None
