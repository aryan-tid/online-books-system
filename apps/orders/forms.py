"""Forms for atomic checkout, saved/new address selection, and payment details."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from django import forms
from django.core.exceptions import ValidationError

from apps.accounts.models import UserAddress
from apps.core.http import get_validation_error_message
from apps.core.validators import (
    CITY_STATE_PATTERN,
    INDIAN_MOBILE_PATTERN,
    INDIAN_PINCODE_PATTERN,
    PERSON_NAME_PATTERN,
    validate_address_line,
    validate_city,
    validate_indian_mobile,
    validate_indian_pincode,
    validate_person_name,
    validate_state,
)

from .models import Order


class CheckoutForm(forms.Form):
    """Collect validated delivery address (saved or new), payment method, and gateway ref."""

    address_choice = forms.CharField(required=False)
    label = forms.CharField(
        max_length=40,
        required=False,
        label="Address Label",
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "Home, Hostel, Office", "minlength": 2, "maxlength": 40}
        ),
    )
    recipient_name = forms.CharField(
        max_length=60,
        required=False,
        label="Recipient Name",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Full name",
                "autocomplete": "shipping name",
                "minlength": 2,
                "maxlength": 60,
                "pattern": PERSON_NAME_PATTERN,
            }
        ),
    )
    phone_number = forms.CharField(
        max_length=15,
        required=False,
        label="Phone Number",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "9876543210",
                "autocomplete": "shipping tel",
                "inputmode": "tel",
                "maxlength": 15,
                "pattern": INDIAN_MOBILE_PATTERN,
            }
        ),
    )
    address_line = forms.CharField(
        required=False,
        label="Street Address",
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "House / Flat no., Building, Street",
                "autocomplete": "shipping street-address",
                "minlength": 5,
                "maxlength": 300,
            }
        ),
    )
    city = forms.CharField(
        max_length=50,
        required=False,
        label="City",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Pune",
                "autocomplete": "shipping address-level2",
                "minlength": 2,
                "maxlength": 50,
                "pattern": CITY_STATE_PATTERN,
            }
        ),
    )
    state = forms.CharField(
        max_length=50,
        required=False,
        label="State",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Maharashtra",
                "autocomplete": "shipping address-level1",
                "minlength": 2,
                "maxlength": 50,
                "pattern": CITY_STATE_PATTERN,
            }
        ),
    )
    pincode = forms.CharField(
        max_length=6,
        required=False,
        label="PIN Code",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "411001",
                "autocomplete": "shipping postal-code",
                "inputmode": "numeric",
                "minlength": 6,
                "maxlength": 6,
                "pattern": INDIAN_PINCODE_PATTERN,
            }
        ),
    )
    save_address = forms.BooleanField(
        required=False,
        label="Save to my address book",
    )
    shipping_address = forms.CharField(
        required=False,
        label="Delivery Address",
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "House / Flat no., Street, City, State, PIN Code",
            }
        ),
    )
    payment_method = forms.ChoiceField(
        label="Payment Method",
        choices=Order.PaymentMethod.choices,
        widget=forms.RadioSelect(),
    )
    expected_total = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
    )
    coupon_code = forms.CharField(
        max_length=32,
        required=False,
        widget=forms.HiddenInput(),
    )

    def __init__(self, *args: Any, user: Any = None, **kwargs: Any) -> None:
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_coupon_code(self) -> str:
        return (self.cleaned_data.get("coupon_code") or "").strip().upper()

    def clean_expected_total(self) -> Decimal | None:
        raw = (self.cleaned_data.get("expected_total") or "").strip()
        if not raw:
            return None
        try:
            return Decimal(raw)
        except InvalidOperation as exc:
            raise ValidationError("Invalid order total snapshot.") from exc

    def _validate_new_address_fields(self, cleaned: dict[str, Any]) -> dict[str, str] | None:
        """Validate new address fields using shared core validators, recording per-field errors."""
        label = " ".join(str(cleaned.get("label") or "Home").split())
        if len(label) < 2:
            self.add_error("label", "Address label must be at least 2 characters.")

        field_validators = (
            ("recipient_name", validate_person_name),
            ("phone_number", validate_indian_mobile),
            ("address_line", validate_address_line),
            ("city", validate_city),
            ("state", validate_state),
            ("pincode", validate_indian_pincode),
        )
        validated: dict[str, str] = {"label": label[:40]}
        for field_name, validator in field_validators:
            try:
                validated[field_name] = validator(cleaned.get(field_name, ""))
            except ValidationError as exc:
                self.add_error(field_name, get_validation_error_message(exc))

        return None if self.errors else validated

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean()
        choice = (cleaned.get("address_choice") or "").strip()
        raw_shipping = (cleaned.get("shipping_address") or "").strip()

        if choice.isdigit() and self.user is not None:
            saved = UserAddress.objects.filter(pk=int(choice), user=self.user).first()
            if saved is None:
                raise ValidationError("Selected delivery address was not found.")
            cleaned["shipping_address"] = saved.formatted_address
            cleaned["new_address_data"] = None
            return cleaned

        if choice == "profile" and self.user is not None and self.user.address.strip():
            cleaned["shipping_address"] = self.user.address.strip()
            cleaned["new_address_data"] = None
            return cleaned

        if choice == "new" or not raw_shipping:
            validated = self._validate_new_address_fields(cleaned)
            if validated is not None:
                cleaned["shipping_address"] = UserAddress.format_shipping_text(**validated)
                cleaned["new_address_data"] = validated
            return cleaned

        if len(raw_shipping) < 8:
            raise ValidationError("Please enter a complete delivery address.")
        cleaned["shipping_address"] = raw_shipping
        cleaned["new_address_data"] = None
        return cleaned
