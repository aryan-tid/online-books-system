"""Forms for custom Admin Portal catalogue management and stock adjustments."""

from __future__ import annotations

import uuid
from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import UploadedFile
from django.db.models import Q

from apps.catalogue.images import MAX_BYTES, normalized_cover

from apps.catalogue.models import Author, Book, Genre
from apps.orders.models import Coupon, Offer
from apps.orders.validators import (
    collect_coupon_field_errors,
    collect_offer_scope_errors,
    collect_promo_field_errors,
)
from apps.core.validators import (
    MAX_BOOK_PRICE,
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
        max_value=MAX_BOOK_PRICE,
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
    cover_image = forms.FileField(
        required=False,
        label="Upload Cover Image",
        widget=forms.ClearableFileInput(
            attrs={"class": "form-control", "accept": "image/jpeg,image/png,image/webp"}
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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields.pop("stock")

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
        if image.size > MAX_BYTES:
            raise ValidationError("Cover image must be 2 MB or smaller.")
        return ContentFile(normalized_cover(image.read(MAX_BYTES + 1)), name=f"{uuid.uuid4().hex}.jpg")

    def clean(self) -> dict:
        cleaned = super().clean()
        if self.data.get("cover_url"):
            raise ValidationError("Upload a local image instead of supplying a cover URL.")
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
        label="Email Address", disabled=True,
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


def _bind_allowed_users_queryset(form: forms.ModelForm) -> None:
    """Avoid loading every active user into promo HTML; bind only existing and submitted IDs."""
    raw_ids: list[int] = []
    if form.is_bound:
        key = form.add_prefix("allowed_users")
        for val in form.data.getlist(key):
            cleaned = str(val).strip()
            if cleaned.isascii() and cleaned.isdigit():
                raw_ids.append(int(cleaned))
    query = Q(pk__in=raw_ids) if raw_ids else Q(pk__in=[])
    if form.instance and form.instance.pk:
        query |= Q(pk__in=form.instance.allowed_users.values_list("pk", flat=True))
    form.fields["allowed_users"].queryset = User.objects.filter(is_active=True).filter(query).order_by("username")


def _validate_promo_shared_fields(form: forms.ModelForm, cleaned: dict) -> None:
    """Validate shared discount, validity window, and segment/user targeting rules."""
    for field, msg in collect_promo_field_errors(cleaned).items():
        if cleaned.get(field) is not None or field == "allowed_users":
            form.add_error(field, msg)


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
        queryset=User.objects.none(),
        required=False,
        widget=forms.SelectMultiple(attrs={"class": "form-control", "size": 4}),
        label="Allowed Users (for Specific Users)",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _bind_allowed_users_queryset(self)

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
        elif scope == Offer.Scope.BOOK:
            cleaned["genre"] = None
        for field, msg in collect_offer_scope_errors(cleaned).items():
            self.add_error(field, msg)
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
        queryset=User.objects.none(),
        required=False,
        widget=forms.SelectMultiple(attrs={"class": "form-control", "size": 4}),
        label="Allowed Users (for Specific Users)",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _bind_allowed_users_queryset(self)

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
        err = collect_coupon_field_errors({"code": code}).get("code")
        if err:
            raise ValidationError(err)
        qs = Coupon.objects.filter(code=code)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("A coupon with this code already exists.")
        return code

    def clean(self) -> dict:
        cleaned = super().clean()
        _validate_promo_shared_fields(self, cleaned)
        for field, msg in collect_coupon_field_errors(cleaned).items():
            if field != "code" and cleaned.get(field) is not None:
                self.add_error(field, msg)
        return cleaned
