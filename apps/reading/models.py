"""Database models for customer wishlist and reading list tracking (DFD D5, D6)."""

from django.conf import settings
from django.db import models


class Wishlist(models.Model):
    """Saved books for future purchase or consideration (DFD D5)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="wishlist_items",
    )
    book = models.ForeignKey(
        "catalogue.Book",
        on_delete=models.CASCADE,
        related_name="wishlisted_by",
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-added_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "book"],
                name="unique_wishlist_per_user_book",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user} saved {self.book.title}"


class ReadingList(models.Model):
    """Personal reading shelf and progress tracker (DFD D6)."""

    class Status(models.TextChoices):
        WANT_TO_READ = "WANT_TO_READ", "Want to Read"
        READING = "READING", "Reading"
        COMPLETED = "COMPLETED", "Completed"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reading_list_items",
    )
    book = models.ForeignKey(
        "catalogue.Book",
        on_delete=models.CASCADE,
        related_name="reading_list_entries",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.WANT_TO_READ,
    )
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status="COMPLETED", completed_at__isnull=False)
                | models.Q(status__in=["READING", "WANT_TO_READ"], completed_at__isnull=True),
                name="reading_completion_matches_status",
            ),
            models.UniqueConstraint(
                fields=["user", "book"],
                name="unique_reading_list_per_user_book",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user} - {self.book.title} ({self.get_status_display()})"
