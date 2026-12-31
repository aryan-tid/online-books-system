"""Template context processors for the in-app notification bell."""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest

from .selectors import bell_context


def notification_bell(request: HttpRequest) -> dict[str, Any]:
    """Expose unread count and recent notifications for authenticated users."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {
            "unread_notification_count": 0,
            "recent_notifications": [],
        }

    return bell_context(user)
