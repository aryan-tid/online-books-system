"""Forms for customer registration, login, and profile preferences."""

from __future__ import annotations

from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.catalogue.models import Genre

User = get_user_model()


class CustomerRegistrationForm(forms.Form):
    """Customer signup form with full name, credentials, and favorite genres."""

    first_name = forms.CharField(
        max_length=150,
        label="Full Name",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Aarav Kulkarni",
                "autocomplete": "name",
            }
        ),
    )
    username = forms.CharField(
        max_length=150,
        label="Username",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "aarav_reader",
                "autocomplete": "username",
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
        queryset=Genre.objects.order_by("name"),
        required=False,
        label="Favorite Genres",
        help_text="Select shelves you enjoy so recommendations work right away.",
        widget=forms.CheckboxSelectMultiple(),
    )

    def clean_username(self) -> str:
        username = self.cleaned_data["username"].strip()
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
                "placeholder": "reader@booksystem.local or username",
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
    """Customer profile, shipping address, reading goal, and genre preferences form."""

    first_name = forms.CharField(
        max_length=150,
        required=True,
        label="First Name",
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "given-name"}),
    )
    last_name = forms.CharField(
        max_length=150,
        required=False,
        label="Last Name",
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "family-name"}),
    )
    email = forms.EmailField(
        required=True,
        label="Email Address",
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "email"}),
    )
    address = forms.CharField(
        required=False,
        label="Default Shipping Address",
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Street address, city, state, PIN code",
                "autocomplete": "street-address",
            }
        ),
    )
    annual_reading_goal = forms.IntegerField(
        min_value=1,
        max_value=365,
        label="Annual Reading Goal (books/year)",
        widget=forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 365}),
    )
    favorite_genres = forms.ModelMultipleChoiceField(
        queryset=Genre.objects.order_by("name"),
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
            "address",
            "annual_reading_goal",
            "favorite_genres",
        ]

    def clean_email(self) -> str:
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Another account already uses this email address.")
        return email
