"""State-changing business logic for customer registration and profile management."""

from __future__ import annotations

import hashlib
import logging
import secrets
from smtplib import SMTPException
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare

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
    user = User.objects.select_for_update().get(pk=user.pk)
    if "first_name" in form_data:
        user.first_name = validate_person_name(form_data["first_name"])
    if "last_name" in form_data:
        raw_last = str(form_data["last_name"] or "").strip()
        user.last_name = validate_person_name(raw_last) if raw_last else ""
    if "address" in form_data:
        user.address = str(form_data["address"]).strip()
    if "annual_reading_goal" in form_data:
        user.annual_reading_goal = validate_reading_goal(form_data["annual_reading_goal"])

    fields = {"first_name", "last_name", "address", "annual_reading_goal"}
    user.save(update_fields=fields.intersection(form_data))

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
    has_default = UserAddress.objects.filter(user=locked_user, is_default=True).exists()
    make_default = bool(data.get("is_default")) or not has_default

    if make_default:
        UserAddress.objects.filter(user=locked_user, is_default=True).exclude(pk=address_id).update(
            is_default=False, updated_at=timezone.now()
        )
    if address_id is not None:
        address = UserAddress.objects.select_for_update().get(pk=address_id, user=locked_user)
        if address.version_token != expected_updated_at:
            raise ValidationError(
                "This address was modified in another tab. Please review the latest details before saving."
            )
        for field, value in cleaned.items():
            setattr(address, field, value)
        address.is_default = make_default or address.is_default
        address.save()
    else:
        address = UserAddress.objects.create(
            user=locked_user,
            is_default=make_default,
            **cleaned,
        )

    _sync_user_default_address(locked_user)
    user.address = locked_user.address
    return address


@transaction.atomic
def set_default_address(user: User, address_id: int) -> UserAddress:
    """Mark one saved address as the user's default and clear others."""
    locked_user = User.objects.select_for_update().get(pk=user.pk)
    address = UserAddress.objects.select_for_update().get(pk=address_id, user=locked_user)
    UserAddress.objects.filter(user=locked_user).filter(is_default=True).exclude(pk=address.pk).update(is_default=False, updated_at=timezone.now())
    if not address.is_default:
        address.is_default = True
        address.save(update_fields=["is_default", "updated_at"])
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
            fallback.save(update_fields=["is_default", "updated_at"])

    _sync_user_default_address(locked_user)
    user.address = locked_user.address


@transaction.atomic
def bootstrap_admin(*, username, email, password, first_name, last_name):
    """Create the initial superuser only. Never promote or reset an existing account."""
    from django.contrib.auth.password_validation import validate_password
    from django.core.validators import validate_email

    if User.objects.filter(is_superuser=True, is_active=True).exists():
        return False
    validate_email(email)
    if User.objects.filter(username__iexact=username).exists() or User.objects.filter(email__iexact=email).exists():
        raise ValidationError("Use a new administrator username and email.")
    if not password or len(password) < 12:
        raise ValidationError("Set a unique administrator password of at least 12 characters.")
    user = User(
        username=validate_username(username), email=email.lower(),
        first_name=validate_person_name(first_name), last_name=validate_person_name(last_name) if last_name else "",
        role=User.Role.ADMIN, is_superuser=True, is_staff=True,
    )
    validate_password(password, user=user)
    user.set_password(password)
    user.full_clean()
    user.save(force_insert=True)
    return True


def verify_admin_code(user, code):
    """Commit OTP attempt counters even when authentication fails."""
    from django_otp.plugins.otp_totp.models import TOTPDevice

    with transaction.atomic():
        device = TOTPDevice.objects.select_for_update().filter(user=user, confirmed=True).first()
        verified = bool(device and code and device.verify_token(code))
    if not verified:
        raise ValidationError("Enter a current administrator code or contact the site operator for enrollment.")
    return device


@transaction.atomic
def enroll_admin_device(username, device, token, *, replace):
    """Only the trusted operator command can enroll or rotate an authenticator."""
    from django_otp.plugins.otp_totp.models import TOTPDevice

    user = User.objects.select_for_update().filter(username=username).first()
    if not user or not user.is_admin_role:
        raise ValidationError("An active portal administrator is required.")
    devices = TOTPDevice.objects.filter(user=user)
    if devices.exists() and not replace:
        raise ValidationError("A device already exists. Use --replace for recovery.")
    devices.delete()
    device.user = user
    device.save()
    if not device.verify_token(token):
        raise ValidationError("The code did not match. Enrollment was cancelled.")

EMAIL_SALT = "accounts.email-confirmation"


@transaction.atomic
def request_confirmation(user, email, origin):
    """Only the newest confirmation link can change the address. Never store the token."""
    if not settings.MAIL_AVAILABLE:
        raise ValidationError("Email delivery is unavailable. Please contact the bookshop.")
    current = User.objects.select_for_update().get(pk=user.pk)
    if current.password != user.password or current.email != user.email:
        raise ValidationError("Your sign-in details changed. Please sign in again.")
    user = current
    token = signing.TimestampSigner(salt=EMAIL_SALT).sign(secrets.token_urlsafe(32))
    path = reverse("accounts:confirm_email", args=[token])
    user.pending_email = email
    user.confirmation_digest = _email_digest(user, token)
    user.save(update_fields=["pending_email", "confirmation_digest"])
    try:
        sent = send_mail(
            "Confirm your Leaf & Spine email",
            f"Sign in to Leaf & Spine and confirm your address within one hour.\n\n{origin}{path}\n\n"
            "If you did not request this, ignore this message.",
            settings.DEFAULT_FROM_EMAIL, [email],
        )
    except (OSError, SMTPException):
        logging.getLogger("obs.security").warning("Email confirmation delivery failed")
        sent = 0
    if not sent:
        raise ValidationError("We could not send the confirmation. Try again from your profile.")


def _email_digest(user, token):
    data = f"{user.pk}:{user.email}:{user.pending_email}:{user.get_session_auth_hash()}:{token}"
    return hashlib.sha256(data.encode()).hexdigest()


@transaction.atomic
def confirm_email(user, token):
    current = User.objects.select_for_update().get(pk=user.pk)
    invalid = "This link has expired or was already used. Request a new link from your profile."
    try:
        signing.TimestampSigner(salt=EMAIL_SALT).unsign(token, max_age=3600)
    except signing.BadSignature as exc:
        raise ValidationError(invalid) from exc
    if not current.pending_email or not constant_time_compare(current.confirmation_digest, _email_digest(current, token)):
        raise ValidationError(invalid)
    if User.objects.filter(email__iexact=current.pending_email).exclude(pk=user.pk).exists():
        raise ValidationError("That email address is no longer available.")
    current.email = current.pending_email
    current.email_confirmed_at = timezone.now()
    current.pending_email = current.confirmation_digest = ""
    try:
        current.save(update_fields=["email", "pending_email", "confirmation_digest", "email_confirmed_at"])
    except IntegrityError as exc:
        raise ValidationError("That email address is no longer available.") from exc


def save_changed_password(user):
    """Invalidate pending email links without overwriting concurrent account edits."""
    user.confirmation_digest = user.pending_email = ""
    user.save(update_fields=["password", "confirmation_digest", "pending_email"])
