"""Shared pure domain validators for Offer and Coupon configuration."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from .models import Offer, PromoDiscountType, PromoTargetSegment


def collect_promo_field_errors(cleaned_data: dict[str, Any]) -> dict[str, str]:
    """Return field-keyed validation errors shared by promotion forms and services."""
    errors: dict[str, str] = {}
    discount_type = cleaned_data.get("discount_type")
    discount_value = cleaned_data.get("discount_value")
    if discount_value is None or discount_value <= Decimal("0.00"):
        errors["discount_value"] = "Discount value must be greater than zero."
    elif discount_type == PromoDiscountType.PERCENTAGE and discount_value > Decimal("100.00"):
        errors["discount_value"] = "Percentage discount cannot exceed 100%."

    valid_from = cleaned_data.get("valid_from")
    valid_until = cleaned_data.get("valid_until")
    if valid_from and valid_until and valid_until <= valid_from:
        errors["valid_until"] = "End date/time must be strictly after start date/time."

    if cleaned_data.get("target_segment") == PromoTargetSegment.SPECIFIC_USERS:
        users = cleaned_data.get("allowed_users")
        has_users = bool(users.exists() if hasattr(users, "exists") else users)
        if not has_users:
            errors["allowed_users"] = "Select at least one customer when targeting Specific Users."
    return errors


def collect_offer_scope_errors(cleaned_data: dict[str, Any]) -> dict[str, str]:
    """Validate Offer scope matches the selected genre/book target."""
    errors: dict[str, str] = {}
    scope = cleaned_data.get("scope")
    if scope == Offer.Scope.GENRE and not cleaned_data.get("genre"):
        errors["genre"] = "Please choose a Genre for a Genre-scoped offer."
    elif scope == Offer.Scope.BOOK and not cleaned_data.get("book"):
        errors["book"] = "Please choose a Book for a Book-scoped offer."
    return errors


def collect_coupon_field_errors(cleaned_data: dict[str, Any]) -> dict[str, str]:
    """Validate coupon code format and numeric thresholds."""
    errors: dict[str, str] = {}
    raw_code = str(cleaned_data.get("code") or "").strip().upper()
    if len(raw_code) < 3:
        errors["code"] = "Coupon code must be at least 3 characters."
    elif not re.fullmatch(r"[A-Z0-9_-]+", raw_code):
        errors["code"] = "Coupon code may only contain letters, numbers, underscores, or hyphens."

    min_order = cleaned_data.get("min_order_amount")
    if min_order is not None and min_order < Decimal("0.00"):
        errors["min_order_amount"] = "Minimum order amount cannot be negative."
    max_disc = cleaned_data.get("max_discount_amount")
    if max_disc is not None and max_disc <= Decimal("0.00"):
        errors["max_discount_amount"] = "Max discount cap must be greater than zero."
    usage_limit = cleaned_data.get("usage_limit")
    if usage_limit is not None and usage_limit < 1:
        errors["usage_limit"] = "Total usage limit must be at least 1."
    per_user = cleaned_data.get("per_user_limit")
    if per_user is not None and per_user < 1:
        errors["per_user_limit"] = "Per-user limit must be at least 1."
    return errors
