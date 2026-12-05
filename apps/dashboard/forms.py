"""Forms for custom Admin Portal catalogue management and stock adjustments."""

from __future__ import annotations

import base64
import binascii
import re
from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.core.validators import URLValidator

from apps.catalogue.models import Author, Book, Genre
from apps.orders.models import Coupon, Offer, PromoDiscountType, PromoTargetSegment
from apps.core.validators import (
    ISBN13_PATTERN,
    PERSON_NAME_PATTERN,
    validate_book_description,
    validate_book_title,
    validate_isbn13,
    validate_non_negative_stock,
    validate_page_count,
    validate_person_name,
    validate_positive_price,
    validate_reading_goal,
)

User = get_user_model()


class AdminBookForm(forms.ModelForm):
    """Create or edit a book with inline Author/Genre creation and SSOT validators."""

    title = forms.CharField(
        min_length=2,
        max_length=255,
        label="Book Title",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., Clean Code",
                "minlength": 2,
                "maxlength": 255,
            }
        ),
    )
    author = forms.ModelChoiceField(
        queryset=Author.objects.order_by("name"),
        required=False,
        empty_label="Select existing author...",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    new_author_name = forms.CharField(
        max_length=200,
        required=False,
        label="Or Add New Author",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Optional: type new author name",
                "maxlength": 200,
            }
        ),
    )
    genre = forms.ModelChoiceField(
        queryset=Genre.objects.order_by("name"),
        required=False,
        empty_label="Select existing genre...",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    new_genre_name = forms.CharField(
        max_length=120,
        required=False,
        label="Or Add New Genre",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Optional: type new genre name",
                "maxlength": 120,
            }
        ),
    )
    publisher_name = forms.CharField(
        max_length=255,
        required=False,
        label="Publisher",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., O'Reilly Media",
                "maxlength": 255,
            }
        ),
    )
    isbn = forms.CharField(
        max_length=20,
        label="ISBN-13",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "9780132350884",
                "pattern": ISBN13_PATTERN,
                "inputmode": "numeric",
            }
        ),
    )
    price = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        label="Selling Price (INR)",
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "step": "0.01",
                "min": "0.01",
                "inputmode": "decimal",
            }
        ),
    )
    mrp = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        required=False,
        label="MRP (INR, optional)",
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "step": "0.01",
                "min": "0.01",
                "placeholder": "Optional higher list price",
                "inputmode": "decimal",
            }
        ),
    )
    stock = forms.IntegerField(
        min_value=0,
        max_value=100000,
        label="Stock Quantity",
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "min": 0,
                "max": 100000,
                "inputmode": "numeric",
            }
        ),
    )
    page_count = forms.IntegerField(
        min_value=1,
        max_value=20000,
        label="Page Count",
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "min": 1,
                "max": 20000,
                "inputmode": "numeric",
            }
        ),
    )
    publication_date = forms.DateField(
        required=False,
        label="Publication Date",
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )
    language = forms.CharField(
        max_length=50,
        initial="English",
        label="Language",
        widget=forms.TextInput(attrs={"class": "form-control", "maxlength": 50}),
    )
    cover_image = forms.ImageField(
        required=False,
        label="Upload Cover Image",
        widget=forms.ClearableFileInput(
            attrs={"class": "form-control", "accept": "image/jpeg,image/png,image/webp"}
        ),
    )
    cover_url = forms.CharField(
        required=False,
        label="External Cover URL (Optional)",
        help_text="Leave blank to auto-generate an archival SVG edition cover.",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "https://... or leave blank for auto SVG cover",
            }
        ),
    )
    description = forms.CharField(
        min_length=10,
        max_length=5000,
        label="Editorial Synopsis / Description",
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 4,
                "minlength": 10,
                "maxlength": 5000,
                "placeholder": "Describe the edition, scope, and key topics...",
            }
        ),
    )

    class Meta:
        model = Book
        fields = [
            "title",
            "author",
            "genre",
            "publisher_name",
            "isbn",
            "price",
            "mrp",
            "stock",
            "page_count",
            "publication_date",
            "language",
            "cover_image",
            "cover_url",
            "description",
        ]

    def clean_title(self) -> str:
        return validate_book_title(self.cleaned_data["title"])

    def clean_isbn(self) -> str:
        isbn = validate_isbn13(self.cleaned_data["isbn"])
        qs = Book.objects.filter(isbn=isbn)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("Another book with this ISBN-13 already exists in the catalogue.")
        return isbn

    def clean_price(self) -> Decimal:
        return validate_positive_price(self.cleaned_data["price"])

    def clean_stock(self) -> int:
        return validate_non_negative_stock(self.cleaned_data["stock"])

    def clean_page_count(self) -> int:
        return validate_page_count(self.cleaned_data["page_count"])

    def clean_description(self) -> str:
        return validate_book_description(self.cleaned_data["description"])

    def clean_new_author_name(self) -> str:
        name = " ".join(str(self.cleaned_data.get("new_author_name") or "").split())
        if name and (len(name) < 2 or not any(ch.isalpha() for ch in name)):
            raise ValidationError("Author name must contain at least 2 alphabetic characters.")
        return name

    def clean_new_genre_name(self) -> str:
        name = " ".join(str(self.cleaned_data.get("new_genre_name") or "").split())
        if name and (len(name) < 2 or not any(ch.isalpha() for ch in name)):
            raise ValidationError("Genre name must contain at least 2 alphabetic characters.")
        return name

    def clean_cover_image(self):
        image = self.cleaned_data.get("cover_image")
        if not image or not isinstance(image, UploadedFile):
            return image
        if image.size > 2 * 1024 * 1024:
            raise ValidationError("Cover image must be 2 MB or smaller.")
        pil_image = getattr(image, "image", None)
        img_format = getattr(pil_image, "format", None)
        if img_format not in {"JPEG", "PNG", "WEBP"}:
            raise ValidationError("Cover image must be a valid JPEG, PNG, or WebP image.")
        width, height = getattr(pil_image, "size", (0, 0))
        if width > 5000 or height > 5000:
            raise ValidationError("Cover image dimensions cannot exceed 5000x5000 pixels.")
        return image

    def clean_cover_url(self) -> str:
        raw = str(self.cleaned_data.get("cover_url") or "").strip()
        if not raw:
            return ""
        svg_prefix = "data:image/svg+xml;base64,"
        if raw.startswith(svg_prefix):
            b64_part = raw[len(svg_prefix):]
            try:
                decoded = base64.b64decode(b64_part, validate=True).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
                raise ValidationError("Invalid base64 SVG cover data URI.") from exc
            if "<svg" not in decoded.lower() or re.search(r"<\s*script|\bon[a-z]+\s*=|javascript:", decoded, re.I):
                raise ValidationError("SVG cover data URI contains unsafe or invalid markup.")
            return raw
        if raw.startswith(("/static/", "/media/")):
            if ".." in raw or "//" in raw or any(ch.isspace() for ch in raw):
                raise ValidationError("Invalid local cover path.")
            return raw
        validator = URLValidator(schemes=["http", "https"])
        validator(raw)
        return raw

    def clean(self) -> dict:
        cleaned = super().clean()
        author = cleaned.get("author")
        new_author = (cleaned.get("new_author_name") or "").strip()
        if not author and not new_author:
            self.add_error("author", "Select an existing author or enter a new author name.")

        genre = cleaned.get("genre")
        new_genre = (cleaned.get("new_genre_name") or "").strip()
        if not genre and not new_genre:
            self.add_error("genre", "Select an existing genre or enter a new genre name.")

        price = cleaned.get("price")
        mrp = cleaned.get("mrp")
        if mrp is not None and price is not None and mrp < price:
            self.add_error("mrp", "MRP must be greater than or equal to the Selling Price.")

        return cleaned


class AdminUserEditForm(forms.ModelForm):
    """Admin form for editing a user's name, email, role, reading goal, and active status."""

    first_name = forms.CharField(
        min_length=2,
        max_length=60,
        label="First Name",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "minlength": 2,
                "maxlength": 60,
                "pattern": PERSON_NAME_PATTERN,
            }
        ),
    )
    last_name = forms.CharField(
        max_length=60,
        required=False,
        label="Last Name",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "maxlength": 60,
                "pattern": PERSON_NAME_PATTERN,
            }
        ),
    )
    email = forms.EmailField(
        label="Email Address",
        widget=forms.EmailInput(attrs={"class": "form-control"}),
    )
    role = forms.ChoiceField(
        choices=User.Role.choices,
        label="Role",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    annual_reading_goal = forms.IntegerField(
        min_value=1,
        max_value=365,
        label="Annual Goal",
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": 1, "max": 365, "inputmode": "numeric"}
        ),
    )
    is_active = forms.BooleanField(required=False, label="Active Account")

    class Meta:
        model = User
        fields = [
            "first_name",
            "last_name",
            "email",
            "role",
            "annual_reading_goal",
            "is_active",
        ]

    def clean_first_name(self) -> str:
        return validate_person_name(self.cleaned_data["first_name"])

    def clean_last_name(self) -> str:
        raw = (self.cleaned_data.get("last_name") or "").strip()
        return validate_person_name(raw) if raw else ""

    def clean_email(self) -> str:
        email = self.cleaned_data["email"].strip().lower()
        qs = User.objects.filter(email__iexact=email)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("Another account already uses this email address.")
        return email

    def clean_annual_reading_goal(self) -> int:
        return validate_reading_goal(self.cleaned_data["annual_reading_goal"])


class AdminGenreForm(forms.ModelForm):
    """Create or edit a catalogue Genre with uniqueness and text validation."""

    name = forms.CharField(
        min_length=2,
        max_length=120,
        label="Genre Name",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., Philosophy & Essays",
                "minlength": 2,
                "maxlength": 120,
            }
        ),
    )
    description = forms.CharField(
        max_length=1000,
        required=False,
        label="Shelf Description",
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "maxlength": 1000,
                "placeholder": "Short editorial summary of books on this shelf...",
            }
        ),
    )

    class Meta:
        model = Genre
        fields = ["name", "description"]

    def clean_name(self) -> str:
        cleaned = " ".join(str(self.cleaned_data.get("name") or "").split())
        if len(cleaned) < 2 or sum(ch.isalpha() for ch in cleaned) < 2:
            raise ValidationError("Genre name must contain at least 2 alphabetic characters.")
        qs = Genre.objects.filter(name__iexact=cleaned)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("A genre with this name already exists.")
        return cleaned

    def clean_description(self) -> str:
        return str(self.cleaned_data.get("description") or "").strip()


class AdminAuthorForm(forms.ModelForm):
    """Create or edit a catalogue Author with uniqueness and bio validation."""

    name = forms.CharField(
        min_length=2,
        max_length=200,
        label="Author Name",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., Vikram Seth",
                "minlength": 2,
                "maxlength": 200,
            }
        ),
    )
    bio = forms.CharField(
        max_length=2000,
        required=False,
        label="Biography",
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "maxlength": 2000,
                "placeholder": "Brief author background and notable subjects...",
            }
        ),
    )

    class Meta:
        model = Author
        fields = ["name", "bio"]

    def clean_name(self) -> str:
        cleaned = " ".join(str(self.cleaned_data.get("name") or "").split())
        if len(cleaned) < 2 or sum(ch.isalpha() for ch in cleaned) < 2:
            raise ValidationError("Author name must contain at least 2 alphabetic characters.")
        qs = Author.objects.filter(name__iexact=cleaned)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("An author with this name already exists.")
        return cleaned

    def clean_bio(self) -> str:
        return str(self.cleaned_data.get("bio") or "").strip()


_PROMO_DATETIME_INPUT_FORMATS = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"]


def _validate_promo_shared_fields(form: forms.ModelForm, cleaned: dict) -> None:
    """Validate shared discount, validity window, and segment/user targeting rules."""
    discount_type = cleaned.get("discount_type")
    discount_value = cleaned.get("discount_value")
    if discount_value is not None:
        if discount_value <= Decimal("0.00"):
            form.add_error("discount_value", "Discount value must be greater than zero.")
        elif discount_type == PromoDiscountType.PERCENTAGE and discount_value > Decimal("100.00"):
            form.add_error("discount_value", "Percentage discount cannot exceed 100%.")

    valid_from = cleaned.get("valid_from")
    valid_until = cleaned.get("valid_until")
    if valid_from and valid_until and valid_until <= valid_from:
        form.add_error("valid_until", "End date/time must be strictly after start date/time.")

    segment = cleaned.get("target_segment")
    allowed_users = cleaned.get("allowed_users")
    if segment == PromoTargetSegment.SPECIFIC_USERS and (not allowed_users or not allowed_users.exists()):
        form.add_error("allowed_users", "Select at least one customer when targeting Specific Users.")


class AdminOfferForm(forms.ModelForm):
    """Create or edit a storefront Offer scoped to All Books, a Genre, or a Book."""

    valid_from = forms.DateTimeField(
        input_formats=_PROMO_DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local", "class": "form-control"},
        ),
    )
    valid_until = forms.DateTimeField(
        input_formats=_PROMO_DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local", "class": "form-control"},
        ),
    )
    allowed_users = forms.ModelMultipleChoiceField(
        queryset=User.objects.filter(is_active=True).order_by("username"),
        required=False,
        widget=forms.SelectMultiple(attrs={"class": "form-control", "size": 4}),
        label="Allowed Users (for Specific Users)",
    )

    class Meta:
        model = Offer
        fields = [
            "title",
            "badge_text",
            "scope",
            "genre",
            "book",
            "target_segment",
            "allowed_users",
            "discount_type",
            "discount_value",
            "valid_from",
            "valid_until",
            "is_active",
        ]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Monsoon Fiction Sale"}),
            "badge_text": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., 15% OFF"}),
            "scope": forms.Select(attrs={"class": "form-control"}),
            "genre": forms.Select(attrs={"class": "form-control"}),
            "book": forms.Select(attrs={"class": "form-control"}),
            "target_segment": forms.Select(attrs={"class": "form-control"}),
            "discount_type": forms.Select(attrs={"class": "form-control"}),
            "discount_value": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.01"}),
        }

    def clean(self) -> dict:
        cleaned = super().clean()
        _validate_promo_shared_fields(self, cleaned)
        scope = cleaned.get("scope")
        if scope == Offer.Scope.ALL_BOOKS:
            cleaned["genre"] = None
            cleaned["book"] = None
        elif scope == Offer.Scope.GENRE:
            cleaned["book"] = None
            if not cleaned.get("genre"):
                self.add_error("genre", "Please choose a Genre for a Genre-scoped offer.")
        elif scope == Offer.Scope.BOOK:
            cleaned["genre"] = None
            if not cleaned.get("book"):
                self.add_error("book", "Please choose a Book for a Book-scoped offer.")
        return cleaned


class AdminCouponForm(forms.ModelForm):
    """Create or edit a Public, Unlisted, or Targeted promotional Coupon."""

    valid_from = forms.DateTimeField(
        input_formats=_PROMO_DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local", "class": "form-control"},
        ),
    )
    valid_until = forms.DateTimeField(
        input_formats=_PROMO_DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local", "class": "form-control"},
        ),
    )
    allowed_users = forms.ModelMultipleChoiceField(
        queryset=User.objects.filter(is_active=True).order_by("username"),
        required=False,
        widget=forms.SelectMultiple(attrs={"class": "form-control", "size": 4}),
        label="Allowed Users (for Specific Users)",
    )

    class Meta:
        model = Coupon
        fields = [
            "code",
            "description",
            "visibility",
            "target_segment",
            "allowed_users",
            "discount_type",
            "discount_value",
            "min_order_amount",
            "max_discount_amount",
            "usage_limit",
            "per_user_limit",
            "valid_from",
            "valid_until",
            "is_active",
        ]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., WELCOME15"}),
            "description": forms.TextInput(attrs={"class": "form-control", "placeholder": "15% off on orders above ₹499"}),
            "visibility": forms.Select(attrs={"class": "form-control"}),
            "target_segment": forms.Select(attrs={"class": "form-control"}),
            "discount_type": forms.Select(attrs={"class": "form-control"}),
            "discount_value": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.01"}),
            "min_order_amount": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "max_discount_amount": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.01", "placeholder": "Optional cap"}),
            "usage_limit": forms.NumberInput(attrs={"class": "form-control", "min": "1", "placeholder": "Unlimited if blank"}),
            "per_user_limit": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
        }

    def clean_code(self) -> str:
        code = str(self.cleaned_data.get("code") or "").strip().upper()
        if len(code) < 3:
            raise ValidationError("Coupon code must be at least 3 characters.")
        if not re.fullmatch(r"[A-Z0-9_-]+", code):
            raise ValidationError("Coupon code may only contain letters, numbers, underscores, or hyphens.")
        qs = Coupon.objects.filter(code=code)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("A coupon with this code already exists.")
        return code

    def clean(self) -> dict:
        cleaned = super().clean()
        _validate_promo_shared_fields(self, cleaned)
        min_order = cleaned.get("min_order_amount")
        if min_order is not None and min_order < Decimal("0.00"):
            self.add_error("min_order_amount", "Minimum order amount cannot be negative.")
        max_disc = cleaned.get("max_discount_amount")
        if max_disc is not None and max_disc <= Decimal("0.00"):
            self.add_error("max_discount_amount", "Max discount cap must be greater than zero.")
        usage_limit = cleaned.get("usage_limit")
        if usage_limit is not None and usage_limit < 1:
            self.add_error("usage_limit", "Total usage limit must be at least 1.")
        per_user = cleaned.get("per_user_limit")
        if per_user is not None and per_user < 1:
            self.add_error("per_user_limit", "Per-user limit must be at least 1.")
        return cleaned
