"""Forms for customer registration, login, and profile preferences."""

from __future__ import annotations

from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Count, Q

from apps.catalogue.models import Genre
from apps.core.validators import (
    CITY_STATE_PATTERN,
    INDIAN_MOBILE_PATTERN,
    INDIAN_PINCODE_PATTERN,
    PERSON_NAME_PATTERN,
    USERNAME_PATTERN,
    validate_address_line,
    validate_city,
    validate_indian_mobile,
    validate_indian_pincode,
    validate_person_name,
    validate_reading_goal,
    validate_state,
    validate_username,
)

from .models import UserAddress

User = get_user_model()


class CustomerRegistrationForm(forms.Form):
    """Customer signup form with full name, credentials, and favorite genres."""

    first_name = forms.CharField(
        min_length=2,
        max_length=60,
        label="Full Name",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Aarav Kulkarni",
                "autocomplete": "name",
                "minlength": 2,
                "maxlength": 60,
                "pattern": PERSON_NAME_PATTERN,
            }
        ),
    )
    username = forms.CharField(
        min_length=3,
        max_length=30,
        label="Username",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "aarav_reader",
                "autocomplete": "username",
                "minlength": 3,
                "maxlength": 30,
                "pattern": USERNAME_PATTERN,
            }
        ),
    )
    email = forms.EmailField(
        label="Email Address",
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "placeholder": "aarav@example.com",
                "autocomplete": "email",
            }
        ),
    )
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(
            attrs={
                "class": "form-control",
                "placeholder": "Minimum 8 characters",
                "autocomplete": "new-password",
            }
        ),
    )
    favorite_genres = forms.ModelMultipleChoiceField(
        queryset=Genre.objects.annotate(book_count=Count("books")).filter(book_count__gt=0).order_by("name"),
        required=False,
        label="Favorite Genres",
        help_text="Select shelves you enjoy so recommendations work right away.",
        widget=forms.CheckboxSelectMultiple(),
    )

    def clean_first_name(self) -> str:
        return validate_person_name(self.cleaned_data["first_name"])

    def clean_username(self) -> str:
        username = validate_username(self.cleaned_data["username"])
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("That username is already taken. Please choose another.")
        return username

    def clean_email(self) -> str:
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email address already exists.")
        return email

    def clean_password(self) -> str:
        password = self.cleaned_data["password"]
        temp_user = User(
            username=self.cleaned_data.get("username", ""),
            email=self.cleaned_data.get("email", ""),
            first_name=self.cleaned_data.get("first_name", ""),
        )
        validate_password(password, user=temp_user)
        return password


class CustomerLoginForm(forms.Form):
    """Editorial login form accepting either email address or username."""

    username = forms.CharField(
        max_length=254,
        label="Email or Username",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "you@example.com or username",
                "autocomplete": "username",
            }
        ),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "class": "form-control",
                "placeholder": "Enter your password",
                "autocomplete": "current-password",
            }
        ),
    )

    def __init__(self, request=None, *args, **kwargs) -> None:
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self) -> dict:
        cleaned_data = super().clean()
        identifier = (cleaned_data.get("username") or "").strip()
        password = cleaned_data.get("password")

        if identifier and password:
            matched_user = User.objects.filter(
                Q(username__iexact=identifier) | Q(email__iexact=identifier)
            ).first()
            if matched_user is not None:
                self.user_cache = authenticate(
                    self.request,
                    username=matched_user.username,
                    password=password,
                )
                if self.user_cache is None and not matched_user.is_active:
                    raise ValidationError("This account is currently inactive.")

            if self.user_cache is None:
                raise ValidationError("Invalid email/username or password. Please try again.")

        return cleaned_data

    def get_user(self):
        return self.user_cache


class ProfileUpdateForm(forms.ModelForm):
    """Customer profile, reading goal, and genre preferences form."""

    first_name = forms.CharField(
        min_length=2,
        max_length=60,
        required=True,
        label="First Name",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "autocomplete": "given-name",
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
                "autocomplete": "family-name",
                "maxlength": 60,
                "pattern": PERSON_NAME_PATTERN,
            }
        ),
    )
    email = forms.EmailField(
        required=True,
        label="Email Address",
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "email"}),
    )
    annual_reading_goal = forms.IntegerField(
        min_value=1,
        max_value=365,
        label="Annual Reading Goal (books/year)",
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": 1, "max": 365, "inputmode": "numeric"}
        ),
    )
    favorite_genres = forms.ModelMultipleChoiceField(
        queryset=Genre.objects.annotate(book_count=Count("books")).filter(book_count__gt=0).order_by("name"),
        required=False,
        label="Favorite Genres",
        widget=forms.CheckboxSelectMultiple(),
    )

    class Meta:
        model = User
        fields = [
            "first_name",
            "last_name",
            "email",
            "annual_reading_goal",
            "favorite_genres",
        ]

    def clean_first_name(self) -> str:
        return validate_person_name(self.cleaned_data["first_name"])

    def clean_last_name(self) -> str:
        last = (self.cleaned_data.get("last_name") or "").strip()
        return validate_person_name(last) if last else ""

    def clean_annual_reading_goal(self) -> int:
        return validate_reading_goal(self.cleaned_data["annual_reading_goal"])

    def clean_email(self) -> str:
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Another account already uses this email address.")
        return email


class UserAddressForm(forms.ModelForm):
    """Create or edit a saved customer delivery address."""

    label = forms.CharField(
        min_length=2,
        max_length=40,
        label="Address Label",
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "Home, Hostel, Office", "minlength": 2, "maxlength": 40}
        ),
    )
    recipient_name = forms.CharField(
        min_length=2,
        max_length=60,
        label="Recipient Name",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Full name",
                "autocomplete": "name",
                "minlength": 2,
                "maxlength": 60,
                "pattern": PERSON_NAME_PATTERN,
            }
        ),
    )
    phone_number = forms.CharField(
        max_length=15,
        label="Phone Number",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "9876543210",
                "autocomplete": "tel",
                "inputmode": "tel",
                "maxlength": 15,
                "pattern": INDIAN_MOBILE_PATTERN,
            }
        ),
    )
    address_line = forms.CharField(
        min_length=5,
        max_length=300,
        label="Street Address",
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "House / Flat no., Building, Street",
                "autocomplete": "street-address",
                "minlength": 5,
                "maxlength": 300,
            }
        ),
    )
    city = forms.CharField(
        min_length=2,
        max_length=50,
        label="City",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Pune",
                "autocomplete": "address-level2",
                "minlength": 2,
                "maxlength": 50,
                "pattern": CITY_STATE_PATTERN,
            }
        ),
    )
    state = forms.CharField(
        min_length=2,
        max_length=50,
        label="State",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Maharashtra",
                "autocomplete": "address-level1",
                "minlength": 2,
                "maxlength": 50,
                "pattern": CITY_STATE_PATTERN,
            }
        ),
    )
    pincode = forms.CharField(
        min_length=6,
        max_length=6,
        label="PIN Code",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "411001",
                "autocomplete": "postal-code",
                "inputmode": "numeric",
                "minlength": 6,
                "maxlength": 6,
                "pattern": INDIAN_PINCODE_PATTERN,
            }
        ),
    )
    is_default = forms.BooleanField(required=False, label="Set as default delivery address")

    def clean_label(self) -> str:
        label = " ".join(self.cleaned_data["label"].split())
        if len(label) < 2:
            raise ValidationError("Address label must be at least 2 characters.")
        return label

    def clean_recipient_name(self) -> str:
        return validate_person_name(self.cleaned_data["recipient_name"])

    def clean_phone_number(self) -> str:
        return validate_indian_mobile(self.cleaned_data["phone_number"])

    def clean_address_line(self) -> str:
        return validate_address_line(self.cleaned_data["address_line"])

    def clean_city(self) -> str:
        return validate_city(self.cleaned_data["city"])

    def clean_state(self) -> str:
        return validate_state(self.cleaned_data["state"])

    def clean_pincode(self) -> str:
        return validate_indian_pincode(self.cleaned_data["pincode"])

    class Meta:
        model = UserAddress
        fields = [
            "label",
            "recipient_name",
            "phone_number",
            "address_line",
            "city",
            "state",
            "pincode",
            "is_default",
        ]
