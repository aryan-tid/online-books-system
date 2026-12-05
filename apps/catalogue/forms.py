"""Forms for customer book ratings and reviews."""

from __future__ import annotations

from django import forms

from apps.core.validators import validate_rating, validate_review_comment


class BookReviewForm(forms.Form):
    """Validate star rating (1-5) and non-empty commentary (10-1000 chars)."""

    rating = forms.IntegerField(
        min_value=1,
        max_value=5,
        label="Rating",
        error_messages={
            "required": "Please select a rating between 1 and 5 stars.",
            "min_value": "Rating must be at least 1 star.",
            "max_value": "Rating cannot exceed 5 stars.",
        },
    )
    comment = forms.CharField(
        min_length=10,
        max_length=1000,
        required=True,
        label="Your Commentary",
        widget=forms.Textarea(
            attrs={
                "id": "review-comment-input",
                "rows": 3,
                "class": "form-control",
                "placeholder": "What stood out about the writing, pacing, or edition? (10-1000 characters)",
                "minlength": 10,
                "maxlength": 1000,
            }
        ),
        error_messages={
            "required": "Please share a short review comment before submitting.",
        },
    )

    def clean_rating(self) -> int:
        return validate_rating(self.cleaned_data["rating"])

    def clean_comment(self) -> str:
        return validate_review_comment(self.cleaned_data.get("comment", ""))
