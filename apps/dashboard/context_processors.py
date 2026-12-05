"""Template context processors for the in-app notification bell."""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest

from .models import Notification


def notification_bell(request: HttpRequest) -> dict[str, Any]:
    """Expose unread count and recent notifications for authenticated users."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {
            "unread_notification_count": 0,
            "recent_notifications": [],
        }

    recent = list(Notification.objects.filter(user=user).order_by("-created_at")[:8])
    unread_count = Notification.objects.filter(user=user, is_read=False).count()
    return {
        "unread_notification_count": unread_count,
        "recent_notifications": recent,
    }
