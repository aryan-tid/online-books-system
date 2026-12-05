"""Database models for user accounts and reading preferences (DFD D1)."""

from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Custom user supporting Customer and Admin roles plus reading preferences."""

    class Role(models.TextChoices):
        CUSTOMER = "CUSTOMER", "Customer"
        ADMIN = "ADMIN", "Admin"

    email = models.EmailField(unique=True)
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.CUSTOMER,
    )
    address = models.TextField(blank=True)
    annual_reading_goal = models.PositiveIntegerField(default=12)
    favorite_genres = models.ManyToManyField(
        "catalogue.Genre",
        blank=True,
        related_name="interested_users",
    )

    class Meta:
        ordering = ["username"]

    def __str__(self) -> str:
        return f"{self.display_name} ({self.role})"

    @property
    def is_admin_role(self) -> bool:
        """Return True if the user has administrator privileges."""
        return self.role == self.Role.ADMIN or self.is_staff

    @property
    def display_name(self) -> str:
        """Return the user's full name if available, otherwise username."""
        full_name = self.get_full_name().strip()
        return full_name or self.username
