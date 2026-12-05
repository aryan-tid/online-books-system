"""State-changing business logic for customer registration and profile management."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.validators import (
    validate_address_line,
    validate_city,
    validate_indian_mobile,
    validate_indian_pincode,
    validate_person_name,
    validate_reading_goal,
    validate_state,
    validate_username,
)
from apps.orders.models import Cart

from .models import UserAddress

User = get_user_model()


@transaction.atomic
def register_customer(form_data: dict[str, Any]) -> User:
    """Create a new customer account, save favorite genres, and initialize an empty Cart."""
    email = str(form_data["email"]).strip().lower()
    username = validate_username(form_data["username"])
    first_name = validate_person_name(form_data.get("first_name", ""))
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
        user.first_name = validate_person_name(form_data["first_name"])
    if "last_name" in form_data:
        raw_last = str(form_data["last_name"] or "").strip()
        user.last_name = validate_person_name(raw_last) if raw_last else ""
    if "email" in form_data:
        user.email = str(form_data["email"]).strip().lower()
    if "address" in form_data:
        user.address = str(form_data["address"]).strip()
    if "annual_reading_goal" in form_data:
        user.annual_reading_goal = validate_reading_goal(form_data["annual_reading_goal"])

    user.save()

    if "favorite_genres" in form_data and form_data["favorite_genres"] is not None:
        user.favorite_genres.set(form_data["favorite_genres"])

    return user


def _validate_address_payload(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize and validate address fields via core SSOT validators."""
    label = " ".join(str(data.get("label", "")).split()) or "Home"
    if len(label) < 2:
        raise ValidationError("Address label must be at least 2 characters.")
    return {
        "label": label[:40],
        "recipient_name": validate_person_name(data.get("recipient_name", "")),
        "phone_number": validate_indian_mobile(data.get("phone_number", "")),
        "address_line": validate_address_line(data.get("address_line", "")),
        "city": validate_city(data.get("city", "")),
        "state": validate_state(data.get("state", "")),
        "pincode": validate_indian_pincode(data.get("pincode", "")),
    }


def _sync_user_default_address(user: User) -> None:
    """Keep legacy User.address synced with the default UserAddress snapshot."""
    default_addr = UserAddress.objects.filter(user=user, is_default=True).first()
    user.address = default_addr.formatted_address if default_addr is not None else ""
    user.save(update_fields=["address"])


@transaction.atomic
def save_user_address(
    user: User,
    data: dict[str, Any],
    address_id: int | None = None,
    expected_updated_at: str | None = None,
) -> UserAddress:
    """Create or update a saved UserAddress with canonical User lock & default sync."""
    locked_user = User.objects.select_for_update().get(pk=user.pk)
    cleaned = _validate_address_payload(data)
    other_exists = UserAddress.objects.filter(user=locked_user).exclude(pk=address_id).exists()
    make_default = bool(data.get("is_default")) or not other_exists

    if address_id is not None:
        address = UserAddress.objects.select_for_update().get(pk=address_id, user=locked_user)
        if expected_updated_at and address.version_token != expected_updated_at:
            raise ValidationError(
                "This address was modified in another tab. Please review the latest details before saving."
            )
        for field, value in cleaned.items():
            setattr(address, field, value)
        address.is_default = make_default
        address.save()
    else:
        address = UserAddress.objects.create(
            user=locked_user,
            is_default=make_default,
            **cleaned,
        )

    if make_default:
        UserAddress.objects.filter(user=locked_user).exclude(pk=address.pk).update(is_default=False)

    _sync_user_default_address(locked_user)
    user.address = locked_user.address
    return address


@transaction.atomic
def set_default_address(user: User, address_id: int) -> UserAddress:
    """Mark one saved address as the user's default and clear others."""
    locked_user = User.objects.select_for_update().get(pk=user.pk)
    address = UserAddress.objects.select_for_update().get(pk=address_id, user=locked_user)
    UserAddress.objects.filter(user=locked_user).exclude(pk=address.pk).update(is_default=False)
    if not address.is_default:
        address.is_default = True
        address.save(update_fields=["is_default"])
    _sync_user_default_address(locked_user)
    user.address = locked_user.address
    return address


@transaction.atomic
def delete_user_address(user: User, address_id: int) -> None:
    """Delete a saved address and promote another address if it was default."""
    locked_user = User.objects.select_for_update().get(pk=user.pk)
    address = UserAddress.objects.select_for_update().get(pk=address_id, user=locked_user)
    was_default = address.is_default
    address.delete()

    if was_default:
        fallback = UserAddress.objects.filter(user=locked_user).first()
        if fallback is not None:
            fallback.is_default = True
            fallback.save(update_fields=["is_default"])

    _sync_user_default_address(locked_user)
    user.address = locked_user.address
