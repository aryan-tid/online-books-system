"""State-changing business logic for catalogue reviews and inventory."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import transaction

from apps.core.validators import validate_rating, validate_review_comment

from .models import Book, Review

User = get_user_model()


@transaction.atomic
def submit_book_review(user: User, book_id: int, rating: int | str, comment: str) -> Review:
    """Create or update a user's rating (1-5) and meaningful comment (10-1000 chars)."""
    parsed_rating = validate_rating(rating)
    cleaned_comment = validate_review_comment(comment)

    book = Book.objects.get(pk=book_id)
    review, _ = Review.objects.update_or_create(
        user=user,
        book=book,
        defaults={
            "rating": parsed_rating,
            "comment": cleaned_comment,
        },
    )
    return review
