"""Read-only queries, search/filter pipelines, and shelf selectors for the catalogue."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from django.core.paginator import Paginator
from django.db.models import Avg, Count, F, Q, QuerySet
from django.http import QueryDict
from django.shortcuts import get_object_or_404

from apps.reading.selectors import get_user_book_states

from .models import Author, Book, Genre

SORT_OPTIONS = [
    ("newest", "Newest Arrivals"),
    ("price_asc", "Price: Low to High"),
    ("price_desc", "Price: High to Low"),
    ("rating", "Highest Rated"),
]

VALID_SORT_KEYS = {key for key, _ in SORT_OPTIONS}
BOOKS_PER_PAGE = 12


def _normalize_sort(sort_by: str | None) -> str:
    """Return a valid sort key, defaulting to 'newest'."""
    if sort_by in VALID_SORT_KEYS:
        return sort_by
    return "newest"


def _annotated_books_queryset() -> QuerySet[Book]:
    """Return base Book queryset with related author/genre and review aggregates."""
    return Book.objects.select_related("author", "genre").annotate(
        avg_rating=Avg("reviews__rating"),
        review_count=Count("reviews", distinct=True),
    )


def _apply_book_sort(queryset: QuerySet[Book], sort_by: str | None = "newest") -> QuerySet[Book]:
    """Apply consistent editorial sorting to an annotated Book queryset."""
    normalized = _normalize_sort(sort_by)
    if normalized == "price_asc":
        return queryset.order_by("price", "title")
    if normalized == "price_desc":
        return queryset.order_by("-price", "title")
    if normalized == "rating":
        return queryset.order_by(
            F("avg_rating").desc(nulls_last=True),
            "-review_count",
            "-created_at",
            "title",
        )
    return queryset.order_by("-created_at", "-id")


def _parse_decimal(value: Any) -> Decimal | None:
    """Safely parse a non-empty price value into a Decimal."""
    if value is None or value == "":
        return None
    try:
        parsed = Decimal(str(value).strip())
        return parsed if parsed >= 0 else None
    except (InvalidOperation, ValueError):
        return None


def _parse_int(value: Any) -> int | None:
    """Safely parse a positive integer ID."""
    if value is None or value == "":
        return None
    try:
        parsed = int(str(value).strip())
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def _parse_bool(value: Any) -> bool:
    """Parse boolean filter values from Python or query parameters."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def get_featured_books(limit: int = 8) -> QuerySet[Book]:
    """Return top-rated and noteworthy books for the storefront showcase."""
    return (
        _annotated_books_queryset()
        .order_by(
            F("avg_rating").desc(nulls_last=True),
            "-review_count",
            "-stock",
            "title",
        )[:limit]
    )


def get_recent_books(limit: int = 8) -> QuerySet[Book]:
    """Return recently added books ordered newest-first."""
    return _annotated_books_queryset().order_by("-created_at", "-id")[:limit]


def get_genre_highlights() -> QuerySet[Genre]:
    """Return all genres annotated with their book counts."""
    return Genre.objects.annotate(book_count=Count("books", distinct=True)).order_by("name")


def search_and_filter_books(
    query: str | None = None,
    genre_slug: str | None = None,
    author_id: int | str | None = None,
    min_price: Decimal | str | float | None = None,
    max_price: Decimal | str | float | None = None,
    in_stock_only: bool | str = False,
    sort_by: str = "newest",
) -> QuerySet[Book]:
    """Search across title, author, ISBN, and description with filters and sorting."""
    qs = _annotated_books_queryset()

    cleaned_query = (query or "").strip()
    if cleaned_query:
        qs = qs.filter(
            Q(title__icontains=cleaned_query)
            | Q(author__name__icontains=cleaned_query)
            | Q(isbn__icontains=cleaned_query)
            | Q(description__icontains=cleaned_query)
        )

    cleaned_genre = (genre_slug or "").strip()
    if cleaned_genre:
        qs = qs.filter(genre__slug=cleaned_genre)

    parsed_author = _parse_int(author_id)
    if parsed_author is not None:
        qs = qs.filter(author_id=parsed_author)

    parsed_min = _parse_decimal(min_price)
    if parsed_min is not None:
        qs = qs.filter(price__gte=parsed_min)

    parsed_max = _parse_decimal(max_price)
    if parsed_max is not None:
        qs = qs.filter(price__lte=parsed_max)

    if _parse_bool(in_stock_only):
        qs = qs.filter(stock__gt=0)

    return _apply_book_sort(qs, sort_by)


def get_book_detail_with_related(slug: str, user: Any = None) -> dict[str, Any]:
    """Return an annotated Book, its ordered reviews, related books, and user states."""
    book = get_object_or_404(_annotated_books_queryset(), slug=slug)
    reviews = book.reviews.select_related("user").order_by("-created_at")
    related_books = (
        _annotated_books_queryset()
        .filter(genre=book.genre)
        .exclude(pk=book.pk)
        .order_by(F("avg_rating").desc(nulls_last=True), "-created_at", "title")[:4]
    )
    book_ids = [book.pk, *related_books.values_list("pk", flat=True)]
    states = get_user_book_states(user, book_ids)
    return {
        "book": book,
        "reviews": reviews,
        "related_books": related_books,
        "is_wishlisted": book.pk in states["wishlisted_ids"],
        "book_reading_status": states["reading_statuses"].get(book.pk, ""),
        **states,
    }


def get_genre_shelf(slug: str, sort_by: str = "newest", user: Any = None) -> dict[str, Any]:
    """Return a Genre (with annotated count) and all its sorted annotated books."""
    genre = get_object_or_404(
        Genre.objects.annotate(book_count=Count("books", distinct=True)),
        slug=slug,
    )
    normalized_sort = _normalize_sort(sort_by)
    books = _apply_book_sort(_annotated_books_queryset().filter(genre=genre), normalized_sort)
    states = get_user_book_states(user, books.values_list("pk", flat=True))
    return {
        "genre": genre,
        "books": books,
        "sort_by": normalized_sort,
        "sort_options": SORT_OPTIONS,
        **states,
    }


def get_author_profile(author_id: int, sort_by: str = "newest", user: Any = None) -> dict[str, Any]:
    """Return an Author (with bio and book count) and all their sorted annotated books."""
    author = get_object_or_404(
        Author.objects.annotate(book_count=Count("books", distinct=True)),
        pk=author_id,
    )
    normalized_sort = _normalize_sort(sort_by)
    books = _apply_book_sort(_annotated_books_queryset().filter(author=author), normalized_sort)
    states = get_user_book_states(user, books.values_list("pk", flat=True))
    return {
        "author": author,
        "books": books,
        "sort_by": normalized_sort,
        "sort_options": SORT_OPTIONS,
        **states,
    }


def get_storefront_home_context(user: Any = None) -> dict[str, Any]:
    """Build context for the Storefront Home page with user reading/wishlist state."""
    featured_books = list(get_featured_books(limit=8))
    recent_books = list(get_recent_books(limit=8))
    states = get_user_book_states(
        user,
        {book.pk for book in featured_books} | {book.pk for book in recent_books},
    )
    return {
        "genres": get_genre_highlights(),
        "featured_books": featured_books,
        "recent_books": recent_books,
        **states,
    }


def _build_without_param_url(params: QueryDict, param_to_remove: str) -> str:
    """Return query string with one filter parameter and pagination removed."""
    updated = params.copy()
    updated.pop(param_to_remove, None)
    updated.pop("page", None)
    encoded = updated.urlencode()
    return f"?{encoded}" if encoded else "?"


def get_book_list_context(params: QueryDict, user: Any = None) -> dict[str, Any]:
    """Build full filter, sort, active-chip, and pagination context for /books/."""
    query = params.get("q", "").strip()
    genre_slug = params.get("genre", "").strip()
    author_raw = params.get("author", "").strip()
    min_price_raw = params.get("min_price", "").strip()
    max_price_raw = params.get("max_price", "").strip()
    in_stock_only = _parse_bool(params.get("in_stock"))
    sort_by = _normalize_sort(params.get("sort"))

    books_qs = search_and_filter_books(
        query=query,
        genre_slug=genre_slug,
        author_id=author_raw,
        min_price=min_price_raw,
        max_price=max_price_raw,
        in_stock_only=in_stock_only,
        sort_by=sort_by,
    )

    paginator = Paginator(books_qs, BOOKS_PER_PAGE)
    page_obj = paginator.get_page(params.get("page"))

    genres = list(get_genre_highlights())
    authors = list(Author.objects.order_by("name"))
    genre_names = {g.slug: g.name for g in genres}
    author_names = {str(a.pk): a.name for a in authors}

    active_filters: list[dict[str, str]] = []
    if query:
        active_filters.append({"label": f'Search: "{query}"', "remove_url": _build_without_param_url(params, "q")})
    if genre_slug and genre_slug in genre_names:
        active_filters.append({"label": f"Genre: {genre_names[genre_slug]}", "remove_url": _build_without_param_url(params, "genre")})
    if author_raw and author_raw in author_names:
        active_filters.append({"label": f"Author: {author_names[author_raw]}", "remove_url": _build_without_param_url(params, "author")})
    if _parse_decimal(min_price_raw) is not None:
        active_filters.append({"label": f"Min: \u20b9{min_price_raw}", "remove_url": _build_without_param_url(params, "min_price")})
    if _parse_decimal(max_price_raw) is not None:
        active_filters.append({"label": f"Max: \u20b9{max_price_raw}", "remove_url": _build_without_param_url(params, "max_price")})
    if in_stock_only:
        active_filters.append({"label": "In Stock Only", "remove_url": _build_without_param_url(params, "in_stock")})

    pagination_params = params.copy()
    pagination_params.pop("page", None)
    states = get_user_book_states(user, [book.pk for book in page_obj.object_list])

    return {
        "page_obj": page_obj,
        "books": page_obj.object_list,
        "total_results": paginator.count,
        "genres": genres,
        "authors": authors,
        "sort_options": SORT_OPTIONS,
        "active_filters": active_filters,
        "base_query_string": pagination_params.urlencode(),
        **states,
        "selected": {
            "q": query,
            "genre": genre_slug,
            "author": _parse_int(author_raw) or "",
            "min_price": min_price_raw,
            "max_price": max_price_raw,
            "in_stock": in_stock_only,
            "sort": sort_by,
        },
    }
