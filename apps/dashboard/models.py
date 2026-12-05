"""Dashboard models including in-app notifications."""

from __future__ import annotations

from django.conf import settings
from django.db import models


class Notification(models.Model):
    """In-app notification alert for customers and administrators."""

    class Category(models.TextChoices):
        ORDER = "ORDER", "Order"
        STOCK = "STOCK", "Stock"
        SYSTEM = "SYSTEM", "System"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    title = models.CharField(max_length=120)
    message = models.CharField(max_length=280)
    link = models.CharField(max_length=255, blank=True)
    category = models.CharField(
        max_length=16,
        choices=Category.choices,
        default=Category.SYSTEM,
    )
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["user", "is_read", "-created_at"],
                name="notif_user_read_created_idx",
            ),
        ]

    def __str__(self) -> str:
        status = "Read" if self.is_read else "Unread"
        return f"[{self.category}] {self.title} ({status})"
