"""Database models for user accounts and reading preferences (DFD D1)."""

from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.validators import (
    validate_address_line,
    validate_city,
    validate_indian_mobile,
    validate_indian_pincode,
    validate_person_name,
    validate_state,
)


class User(AbstractUser):
    """Custom user supporting Customer and Admin roles plus reading preferences."""

    class Role(models.TextChoices):
        CUSTOMER = "CUSTOMER", "Customer"
        ADMIN = "ADMIN", "Admin"

    email = models.EmailField(unique=True)
    email_confirmed_at = models.DateTimeField(null=True, editable=False)
    pending_email = models.EmailField(blank=True, editable=False)
    confirmation_digest = models.CharField(max_length=64, blank=True, editable=False)
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.CUSTOMER,
    )
    address = models.TextField(blank=True)
    annual_reading_goal = models.PositiveIntegerField(
        default=12,
        validators=[MinValueValidator(1), MaxValueValidator(365)],
    )
    favorite_genres = models.ManyToManyField(
        "catalogue.Genre",
        blank=True,
        related_name="interested_users",
    )

    class Meta:
        ordering = ["username"]
        constraints = [
            models.CheckConstraint(condition=models.Q(annual_reading_goal__range=(1, 365)), name="goal_1_to_365"),
        ]

    def __str__(self) -> str:
        return f"{self.display_name} ({self.role})"

    @property
    def is_admin_role(self) -> bool:
        """Return True if the user has administrator privileges."""
        return self.is_active and self.has_admin_assignment

    @property
    def has_admin_assignment(self) -> bool:
        """Inactive administrators still need protection from delegated account editors."""
        return self.role == self.Role.ADMIN or self.is_superuser

    def protected_from(self, actor: "User") -> bool:
        return self.is_superuser or (self.has_admin_assignment and not actor.is_superuser and self.pk != actor.pk)

    @property
    def display_name(self) -> str:
        """Return the user's full name if available, otherwise username."""
        full_name = self.get_full_name().strip()
        return full_name or self.username

    @property
    def initials(self) -> str:
        """Return 1-2 uppercase initials for the user's navbar avatar badge."""
        first = (self.first_name or "").strip()
        last = (self.last_name or "").strip()
        if first and last:
            return f"{first[0]}{last[0]}".upper()
        parts = first.split()
        if len(parts) >= 2:
            return f"{parts[0][0]}{parts[-1][0]}".upper()
        if first:
            return first[:2].upper()
        return (self.username or "U")[:2].upper()


class UserAddress(models.Model):
    """Saved delivery address entry belonging to a customer's address book."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="addresses",
    )
    label = models.CharField(max_length=40, default="Home")
    recipient_name = models.CharField(max_length=60, validators=[validate_person_name])
    phone_number = models.CharField(max_length=15, validators=[validate_indian_mobile])
    address_line = models.TextField(validators=[validate_address_line])
    city = models.CharField(max_length=50, validators=[validate_city])
    state = models.CharField(max_length=50, validators=[validate_state])
    pincode = models.CharField(max_length=6, validators=[validate_indian_pincode])
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_default", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user"], condition=models.Q(is_default=True), name="one_default_address"),
        ]

    def __str__(self) -> str:
        return f"{self.label}: {self.recipient_name} ({self.city})"

    @property
    def version_token(self) -> str:
        """Return optimistic concurrency version string derived from updated_at."""
        return self.updated_at.isoformat() if self.updated_at else ""

    @staticmethod
    def format_shipping_text(
        *,
        recipient_name: str,
        phone_number: str,
        address_line: str,
        city: str,
        state: str,
        pincode: str,
        label: str = "",
    ) -> str:
        """Format delivery fields into a canonical multi-line shipping string."""
        header = f"{recipient_name} ({label})" if label else recipient_name
        return (
            f"{header}\n"
            f"{address_line}\n"
            f"{city}, {state} - {pincode}\n"
            f"Phone: {phone_number}"
        )

    @property
    def formatted_address(self) -> str:
        """Return canonical shipping text for Order.shipping_address snapshots."""
        return self.format_shipping_text(
            recipient_name=self.recipient_name,
            phone_number=self.phone_number,
            address_line=self.address_line,
            city=self.city,
            state=self.state,
            pincode=self.pincode,
            label=self.label,
        )
