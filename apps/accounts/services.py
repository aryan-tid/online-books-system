"""State-changing business logic for customer registration and profile management."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.orders.models import Cart

User = get_user_model()


@transaction.atomic
def register_customer(form_data: dict[str, Any]) -> User:
    """Create a new customer account, save favorite genres, and initialize an empty Cart."""
    email = str(form_data["email"]).strip().lower()
    username = str(form_data["username"]).strip()
    first_name = str(form_data.get("first_name", "")).strip()
    password = form_data["password"]
    favorite_genres = form_data.get("favorite_genres")

    user = User.objects.create_user(
        username=username,
        email=email,
        password=password,
        first_name=first_name,
        role=User.Role.CUSTOMER,
    )

    if favorite_genres is not None:
        user.favorite_genres.set(favorite_genres)

    Cart.objects.get_or_create(user=user)
    return user


@transaction.atomic
def update_user_profile(user: User, form_data: dict[str, Any]) -> User:
    """Update a user's profile fields, shipping address, reading goal, and genres."""
    if "first_name" in form_data:
        user.first_name = str(form_data["first_name"]).strip()
    if "last_name" in form_data:
        user.last_name = str(form_data["last_name"]).strip()
    if "email" in form_data:
        user.email = str(form_data["email"]).strip().lower()
    if "address" in form_data:
        user.address = str(form_data["address"]).strip()
    if "annual_reading_goal" in form_data:
        try:
            goal = int(form_data["annual_reading_goal"])
        except (TypeError, ValueError) as exc:
            raise ValidationError("Annual reading goal must be a valid integer.") from exc
        if goal < 1 or goal > 365:
            raise ValidationError("Annual reading goal must be between 1 and 365 books.")
        user.annual_reading_goal = goal

    user.save()

    if "favorite_genres" in form_data and form_data["favorite_genres"] is not None:
        user.favorite_genres.set(form_data["favorite_genres"])

    return user
