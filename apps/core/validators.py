"""Single Source of Truth (SSOT) input validators and HTML5 pattern constants."""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError

PERSON_NAME_PATTERN = r"[\p{L}][\p{L}\p{M} .'’\-]{1,59}"
USERNAME_PATTERN = r"[a-zA-Z0-9_]{3,30}"
INDIAN_MOBILE_PATTERN = r"(?:\+91[\s\-]?)?[6-9]\d{9}"
INDIAN_PINCODE_PATTERN = r"[1-9][0-9]{5}"
CITY_STATE_PATTERN = r"[A-Za-z][A-Za-z ]{1,49}"
UPI_ID_PATTERN = r"[a-zA-Z0-9.\-_]{2,}@[a-zA-Z]{2,}"
ISBN13_PATTERN = r"97[89][0-9\-\s]{10,16}"

_USERNAME_RE = re.compile(r"^[a-z0-9_]{3,30}$")
_INDIAN_MOBILE_RE = re.compile(r"^[6-9]\d{9}$")
_INDIAN_PINCODE_RE = re.compile(r"^[1-9][0-9]{5}$")
_CITY_STATE_RE = re.compile(r"^[A-Za-z][A-Za-z ]{1,49}$")
_UPI_ID_RE = re.compile(r"^[a-zA-Z0-9.\-_]{2,}@[a-zA-Z]{2,}$")
_GATEWAY_REF_RE = re.compile(r"^(?:pay_sim_[A-Za-z0-9]{4,40}|TXN-[A-Za-z0-9]{4,40})$")
_ISBN13_RE = re.compile(r"^97[89]\d{10}$")


def validate_person_name(value: str) -> str:
    """Accept Unicode letters, combining marks and common name punctuation."""
    cleaned = unicodedata.normalize("NFC", " ".join(str(value or "").split()))
    if (not 2 <= len(cleaned) <= 60 or not cleaned[0].isalpha() or
            any(unicodedata.category(ch)[0] not in {"L", "M"} and ch not in " .-'’" for ch in cleaned)):
        raise ValidationError("Use 2 to 60 characters, starting with a letter.")
    return cleaned


def validate_username(value: str) -> str:
    """Normalize and validate username (3-30 lowercase alphanumeric or underscores)."""
    normalized = str(value or "").strip().lower()
    if not _USERNAME_RE.match(normalized):
        raise ValidationError(
            "Username must be 3 to 30 characters using letters, numbers, or underscores only."
        )
    return normalized


def validate_indian_mobile(value: str) -> str:
    """Validate and normalize a 10-digit Indian mobile number (optional +91 stripped)."""
    compact = re.sub(r"[\s\-]+", "", str(value or "").strip())
    if compact.startswith("+91"):
        compact = compact[3:]
    if not _INDIAN_MOBILE_RE.match(compact):
        raise ValidationError("Enter a valid 10-digit Indian mobile number starting with 6-9.")
    return compact


def validate_indian_pincode(value: str) -> str:
    """Validate a 6-digit Indian PIN code (100000-999999)."""
    cleaned = str(value or "").strip()
    if not _INDIAN_PINCODE_RE.match(cleaned):
        raise ValidationError("Enter a valid 6-digit Indian PIN code.")
    return cleaned


def validate_address_line(value: str) -> str:
    """Validate meaningful non-whitespace street address (5-300 chars)."""
    cleaned = " ".join(str(value or "").split())
    if len(cleaned) < 5 or len(cleaned) > 300 or not any(ch.isalnum() for ch in cleaned):
        raise ValidationError("Street address must be between 5 and 300 meaningful characters.")
    return cleaned


def validate_city_or_state(value: str, *, field_label: str = "Location") -> str:
    """Validate city or state name (2-50 letters and spaces)."""
    cleaned = " ".join(str(value or "").split())
    if not _CITY_STATE_RE.match(cleaned):
        raise ValidationError(
            f"{field_label} must be 2 to 50 characters using letters and spaces only."
        )
    return cleaned


def validate_city(value: str) -> str:
    """Validate a city name."""
    return validate_city_or_state(value, field_label="City")


def validate_state(value: str) -> str:
    """Validate a state name."""
    return validate_city_or_state(value, field_label="State")


def validate_review_comment(value: str) -> str:
    """Validate book review commentary (10-1000 meaningful characters)."""
    cleaned = str(value or "").strip()
    if len(cleaned) < 10 or len(cleaned) > 1000:
        raise ValidationError("Review comment must be between 10 and 1000 characters.")
    return cleaned


def validate_rating(value: int | str) -> int:
    """Validate integer star rating between 1 and 5."""
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Please choose a rating between 1 and 5 stars.") from exc
    if parsed < 1 or parsed > 5:
        raise ValidationError("Rating must be between 1 and 5 stars.")
    return parsed


def validate_reading_goal(value: int | str) -> int:
    """Validate integer annual reading goal between 1 and 365."""
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Annual reading goal must be a whole number.") from exc
    if parsed < 1 or parsed > 365:
        raise ValidationError("Annual reading goal must be between 1 and 365 books.")
    return parsed


def validate_upi_id(value: str) -> str:
    """Validate UPI ID format (e.g. reader@okicici)."""
    cleaned = str(value or "").strip()
    if not _UPI_ID_RE.match(cleaned):
        raise ValidationError("Enter a valid UPI ID (e.g. reader@okicici).")
    return cleaned


def validate_gateway_reference(value: str) -> str:
    """Validate simulated payment gateway reference token when supplied."""
    cleaned = str(value or "").strip()
    if cleaned and not _GATEWAY_REF_RE.match(cleaned):
        raise ValidationError("Invalid payment gateway reference token.")
    return cleaned


def validate_isbn13(value: str) -> str:
    """Validate and normalize a 13-digit ISBN starting with 978 or 979."""
    compact = re.sub(r"[\s\-]+", "", str(value or "").strip())
    if not _ISBN13_RE.match(compact):
        raise ValidationError("Enter a valid 13-digit ISBN-13 starting with 978 or 979.")
    return compact


MAX_BOOK_PRICE = Decimal("999999.99")
MAX_LINE_QUANTITY = 100_000


def validate_positive_price(value: Decimal | int | float | str) -> Decimal:
    """Validate that a book price is a positive decimal value."""
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError, ValueError) as exc:
        raise ValidationError("Enter a valid price in rupees.") from exc
    if parsed <= Decimal("0.00"):
        raise ValidationError("Book price must be greater than zero.")
    if parsed > MAX_BOOK_PRICE:
        raise ValidationError("Book price cannot exceed ₹9,99,999.99.")
    return parsed.quantize(Decimal("0.01"))


def validate_non_negative_stock(value: int | str) -> int:
    """Validate that stock quantity is a non-negative integer."""
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Stock quantity must be a whole number.") from exc
    if parsed < 0 or parsed > 100000:
        raise ValidationError("Stock quantity must be between 0 and 100,000.")
    return parsed


def validate_page_count(value: int | str) -> int:
    """Validate that book page count is a positive integer."""
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Page count must be a whole number.") from exc
    if parsed < 1 or parsed > 20000:
        raise ValidationError("Page count must be between 1 and 20,000 pages.")
    return parsed


def validate_book_title(value: str) -> str:
    """Validate book title length and meaningful characters."""
    cleaned = " ".join(str(value or "").split())
    if len(cleaned) < 2 or len(cleaned) > 255 or not any(ch.isalnum() for ch in cleaned):
        raise ValidationError("Book title must be between 2 and 255 meaningful characters.")
    return cleaned


def validate_book_description(value: str) -> str:
    """Validate book description length and meaningful characters."""
    cleaned = str(value or "").strip()
    if len(cleaned) < 10 or len(cleaned) > 5000:
        raise ValidationError("Book description must be between 10 and 5000 characters.")
    return cleaned
