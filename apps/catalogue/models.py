"""Database models for catalogue genres, authors, books, and reviews (DFD D2, D3, D4, D11)."""

import re
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles.storage import staticfiles_storage
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q

from apps.core.validators import MAX_BOOK_PRICE, validate_review_comment

_STATIC_COVER_RE = re.compile(
    r"^/static/(images/covers/[0-9]{13})(?:\.[a-f0-9]{12})?\.(jpg|jpeg|png|webp|avif)$"
)


def _resolve_static_cover_url(rel_path: str) -> str:
    """Resolve a local static cover through Django's configured staticfiles storage."""
    source_file = Path(settings.BASE_DIR) / "static" / rel_path
    if not source_file.is_file():
        return ""
    try:
        return staticfiles_storage.url(rel_path)
    except ValueError:
        return ""


def _static_cover_variant(cover_url: str, suffix: str) -> str:
    """Return hashed companion WebP/AVIF URL if the local static derivative exists."""
    static_url = getattr(settings, "STATIC_URL", "/static/")
    if not cover_url or not cover_url.startswith(f"{static_url}images/covers/"):
        return ""
    normalized = cover_url.removeprefix(static_url)
    match = re.fullmatch(r"(images/covers/[0-9]{13})(?:\.[a-f0-9]{12})?\.(?:jpg|jpeg|png)", normalized, re.I)
    if not match:
        return ""
    return _resolve_static_cover_url(f"{match.group(1)}{suffix}")


class Genre(models.Model):
    """Book category / genre (DFD D3, ER GENRES)."""

    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Author(models.Model):
    """Book author (DFD D4, ER AUTHORS)."""

    name = models.CharField(max_length=200)
    bio = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Book(models.Model):
    """Book inventory record (DFD D2, ER BOOKS)."""

    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=280, unique=True)
    author = models.ForeignKey(
        Author,
        on_delete=models.PROTECT,
        related_name="books",
    )
    genre = models.ForeignKey(
        Genre,
        on_delete=models.PROTECT,
        related_name="books",
    )
    publisher_name = models.CharField(max_length=255, blank=True)
    isbn = models.CharField(max_length=13, unique=True)
    mrp = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    stock = models.PositiveIntegerField(default=0)
    cover_image = models.ImageField(upload_to="books/covers/", blank=True, null=True)
    cover_url = models.TextField(blank=True)
    publication_date = models.DateField(null=True, blank=True)
    language = models.CharField(max_length=50, default="English")
    page_count = models.PositiveIntegerField(default=0)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "title"]
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gt=0, price__lte=MAX_BOOK_PRICE),
                name="book_price_in_range",
            ),
            models.CheckConstraint(
                condition=Q(mrp__isnull=True) | Q(mrp__gte=F("price")),
                name="book_mrp_gte_price",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.isbn})"

    LOW_STOCK_THRESHOLD = 5

    @classmethod
    def stock_alert_level(cls, stock: int) -> str | None:
        """Classify inventory level into 'out', 'low', or None."""
        if stock <= 0:
            return "out"
        if stock <= cls.LOW_STOCK_THRESHOLD:
            return "low"
        return None

    @property
    def is_in_stock(self) -> bool:
        """Return True when at least one copy is available."""
        return self.stock > 0

    @property
    def is_low_stock(self) -> bool:
        """Return True when remaining inventory is between 1 and LOW_STOCK_THRESHOLD copies."""
        return self.stock_alert_level(self.stock) == "low"

    @property
    def display_cover(self) -> str:
        """Allow only local raster assets and server-generated fallback covers."""
        if self.cover_image:
            return self.cover_image.url
        if self.cover_url.startswith("data:image/svg+xml;base64,"):
            return self.cover_url
        match = _STATIC_COVER_RE.fullmatch(self.cover_url)
        if match:
            resolved = _resolve_static_cover_url(f"{match.group(1)}.{match.group(2)}")
            return resolved or self.cover_url
        return ""

    @property
    def display_cover_webp(self) -> str:
        """Return companion WebP URL when a static local cover derivative exists."""
        return _static_cover_variant(self.display_cover, ".webp")

    @property
    def display_cover_avif(self) -> str:
        """Return companion AVIF URL when a static local cover derivative exists."""
        return _static_cover_variant(self.display_cover, ".avif")

    @property
    def has_mrp_discount(self) -> bool:
        """Return True when MRP is set and strictly greater than selling price."""
        return bool(self.mrp is not None and self.mrp > self.price)

    @property
    def mrp_discount_percent(self) -> int:
        """Return rounded percentage discount off MRP."""
        if not self.has_mrp_discount or not self.mrp:
            return 0
        return round(((self.mrp - self.price) / self.mrp) * 100)


class Review(models.Model):
    """Customer rating and textual review for a book (DFD D11)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reviews",
    )
    book = models.ForeignKey(
        Book,
        on_delete=models.CASCADE,
        related_name="reviews",
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    comment = models.TextField(blank=True, validators=[validate_review_comment])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(rating__gte=1) & Q(rating__lte=5),
                name="review_rating_between_1_and_5",
            ),
            models.UniqueConstraint(
                fields=["user", "book"],
                name="unique_review_per_user_book",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.book.title} - {self.rating}/5 by {self.user}"
