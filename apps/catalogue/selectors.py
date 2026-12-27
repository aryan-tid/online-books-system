"""Read-only queries, search/filter pipelines, and shelf selectors for the catalogue."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from django.core.paginator import Paginator
from django.db.models import Avg, BooleanField, Case, Count, Exists, F, OuterRef, Prefetch, Q, QuerySet, Value, When
from django.http import QueryDict
from django.shortcuts import get_object_or_404
from django.urls import reverse

from apps.orders.models import Order, OrderItem
from apps.orders.selectors import attach_pricing_to_books, get_storefront_promo_strip
from apps.reading.models import ReadingList, Wishlist
from apps.reading.selectors import get_user_book_states

from .models import Author, Book, Genre, Review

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
    """Return populated genres annotated with their book counts."""
    return (
        Genre.objects.annotate(book_count=Count("books", distinct=True))
        .filter(book_count__gt=0)
        .order_by("name")
    )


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
    parsed_max = _parse_decimal(max_price)
    if parsed_min is not None and parsed_max is not None and parsed_min > parsed_max:
        parsed_min, parsed_max = parsed_max, parsed_min

    if parsed_min is not None:
        qs = qs.filter(price__gte=parsed_min)

    if parsed_max is not None:
        qs = qs.filter(price__lte=parsed_max)

    if _parse_bool(in_stock_only):
        qs = qs.filter(stock__gt=0)

    return _apply_book_sort(qs, sort_by)


def get_book_detail_with_related(slug: str, user: Any = None) -> dict[str, Any]:
    """Return an annotated Book, verified reviews, related books, and user states."""
    book = get_object_or_404(_annotated_books_queryset(), slug=slug)
    purchased_subquery = OrderItem.objects.filter(
        book=book,
        order__user_id=OuterRef("user_id"),
    ).exclude(order__status=Order.Status.CANCELLED)
    completed_subquery = ReadingList.objects.filter(
        book=book,
        user_id=OuterRef("user_id"),
        status=ReadingList.Status.COMPLETED,
    )
    reviews = (
        book.reviews.select_related("user")
        .annotate(
            is_verified_buyer=Case(
                When(Exists(purchased_subquery), then=Value(True)),
                When(Exists(completed_subquery), then=Value(True)),
                default=Value(False),
                output_field=BooleanField(),
            )
        )
        .order_by("-created_at")
    )
    more_by_author = list(
        _annotated_books_queryset()
        .filter(author=book.author)
        .exclude(pk=book.pk)
        .order_by(F("avg_rating").desc(nulls_last=True), "-created_at", "title")[:4]
    )
    author_book_ids = {b.pk for b in more_by_author}
    related_books = list(
        _annotated_books_queryset()
        .filter(genre=book.genre)
        .exclude(pk__in={book.pk, *author_book_ids})
        .order_by(F("avg_rating").desc(nulls_last=True), "-created_at", "title")[:4]
    )
    rating_counts = {
        row["rating"]: row["count"]
        for row in book.reviews.values("rating").annotate(count=Count("id"))
    }
    total_reviews = sum(rating_counts.values())
    rating_breakdown = [
        {
            "stars": stars,
            "count": rating_counts.get(stars, 0),
            "pct": round((rating_counts.get(stars, 0) / total_reviews) * 100) if total_reviews else 0,
        }
        for stars in (5, 4, 3, 2, 1)
    ]
    book_ids = [
        book.pk,
        *(b.pk for b in more_by_author),
        *(related.pk for related in related_books),
    ]
    attach_pricing_to_books([book, *more_by_author, *related_books], user=user)
    states = get_user_book_states(user, book_ids)
    user_review = (
        book.reviews.filter(user=user).first()
        if user and getattr(user, "is_authenticated", False)
        else None
    )
    book_jsonld: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Book",
        "name": book.title,
        "isbn": book.isbn,
        "author": {"@type": "Person", "name": book.author.name},
        "genre": book.genre.name,
        "inLanguage": book.language or "English",
        "offers": {
            "@type": "Offer",
            "price": str(book.pricing["effective_price"] if getattr(book, "pricing", None) else book.price),
            "priceCurrency": "INR",
            "availability": "https://schema.org/InStock" if book.is_in_stock else "https://schema.org/OutOfStock",
        },
    }
    if book.publisher_name:
        book_jsonld["publisher"] = {"@type": "Organization", "name": book.publisher_name}
    if book.page_count:
        book_jsonld["numberOfPages"] = book.page_count
    if book.publication_date:
        book_jsonld["datePublished"] = book.publication_date.isoformat()
    if total_reviews and book.avg_rating:
        book_jsonld["aggregateRating"] = {
            "@type": "AggregateRating",
            "ratingValue": round(float(book.avg_rating), 2),
            "reviewCount": total_reviews,
        }

    return {
        "book": book,
        "book_jsonld": book_jsonld,
        "reviews": reviews,
        "more_by_author": more_by_author,
        "related_books": related_books,
        "rating_breakdown": rating_breakdown,
        "total_reviews": total_reviews,
        "user_review": user_review,
        "rating_choices": [5, 4, 3, 2, 1],
        "is_wishlisted": book.pk in states["wishlisted_ids"],
        "book_reading_status": states["reading_statuses"].get(book.pk, ""),
        **states,
    }


def get_personalized_recommendations(user: Any, limit: int = 4) -> list[Book]:
    """Return deterministic, explainable book recommendations with reason tags."""
    if not user or not getattr(user, "is_authenticated", False):
        fallback = list(
            _annotated_books_queryset().order_by(
                F("avg_rating").desc(nulls_last=True),
                "-review_count",
                "-stock",
                "title",
            )[:limit]
        )
        for book in fallback:
            book.recommendation_reason = (
                "Top-rated edition across our shelves"
                if book.avg_rating
                else "Curated archival pick"
            )
        return fallback

    completed_ids = set(
        ReadingList.objects.filter(
            user=user,
            status__in=(ReadingList.Status.COMPLETED, ReadingList.Status.READING),
        ).values_list("book_id", flat=True)
    )
    owned_ids = set(
        OrderItem.objects.filter(order__user=user)
        .exclude(order__status=Order.Status.CANCELLED)
        .values_list("book_id", flat=True)
    )
    excluded_ids = completed_ids | owned_ids

    fav_genre_ids = set(user.favorite_genres.values_list("id", flat=True))
    high_rated_genre_ids = set(
        Review.objects.filter(user=user, rating__gte=4).values_list("book__genre_id", flat=True)
    )
    completed_genre_ids = set(
        ReadingList.objects.filter(user=user, status=ReadingList.Status.COMPLETED).values_list(
            "book__genre_id", flat=True
        )
    )
    wishlist_genre_ids = set(
        Wishlist.objects.filter(user=user).values_list("book__genre_id", flat=True)
    )

    candidates = list(_annotated_books_queryset().exclude(pk__in=excluded_ids))
    scored: list[tuple[tuple[float, float, int, str], Book]] = []

    for book in candidates:
        signal_score = 0.0
        reasons: list[str] = []

        if book.genre_id in fav_genre_ids:
            signal_score += 4.0
            reasons.append(f"Matches your favorite genre: {book.genre.name}")
        if book.genre_id in high_rated_genre_ids:
            signal_score += 3.0
            reasons.append(f"Because you highly rated books in {book.genre.name}")
        if book.genre_id in completed_genre_ids:
            signal_score += 2.5
            reasons.append(f"Because you enjoyed books in {book.genre.name}")
        if book.genre_id in wishlist_genre_ids:
            signal_score += 2.0
            reasons.append(f"Inspired by your wishlist in {book.genre.name}")

        avg_rating = float(book.avg_rating or 0.0)
        review_count = int(book.review_count or 0)
        total_score = signal_score + avg_rating + min(review_count, 10) * 0.05 + (0.2 if book.is_in_stock else 0.0)
        book.recommendation_reason = (
            reasons[0]
            if reasons
            else ("Top-rated edition across our shelves" if book.avg_rating else "Curated archival pick")
        )
        scored.append(((-total_score, -avg_rating, -review_count, book.title), book))

    scored.sort(key=lambda item: item[0])
    return [book for _, book in scored[:limit]]


def _author_initials(name: str) -> str:
    """Return 1-2 uppercase initials for an author's editorial monogram."""
    parts = [p for p in str(name or "").replace(".", " ").split() if p]
    if len(parts) >= 2:
        return f"{parts[0][0]}{parts[-1][0]}".upper()
    if parts:
        return parts[0][:2].upper()
    return "AU"


def get_all_genres_directory(query: str | None = None) -> list[Genre]:
    """Return genres annotated with counts, avg ratings, and top 3 prefetched books."""
    cleaned_query = (query or "").strip()
    top_books_qs = (
        Book.objects.select_related("author", "genre")
        .annotate(avg_rating=Avg("reviews__rating"))
        .order_by(F("avg_rating").desc(nulls_last=True), "-created_at", "title")
    )
    genres_qs = (
        Genre.objects.annotate(
            book_count=Count("books", distinct=True),
            avg_rating=Avg("books__reviews__rating"),
        )
        .filter(book_count__gt=0)
        .prefetch_related(Prefetch("books", queryset=top_books_qs, to_attr="prefetched_books"))
    )

    if cleaned_query:
        genres_qs = genres_qs.filter(
            Q(name__icontains=cleaned_query) | Q(description__icontains=cleaned_query)
        )

    genres = list(genres_qs.order_by("name"))
    for genre in genres:
        genre.top_books = list(getattr(genre, "prefetched_books", []))[:3]
    return genres


def get_all_authors_directory(
    query: str | None = None,
    letter: str | None = None,
) -> dict[str, Any]:
    """Return authors annotated with book count & avg rating, filtered by query and A-Z letter."""
    cleaned_query = (query or "").strip()
    cleaned_letter = (letter or "").strip().upper()
    if len(cleaned_letter) != 1 or not cleaned_letter.isalpha() or not cleaned_letter.isascii():
        cleaned_letter = ""

    authors_qs = Author.objects.annotate(
        book_count=Count("books", distinct=True),
        avg_rating=Avg("books__reviews__rating"),
    )
    if cleaned_query:
        authors_qs = authors_qs.filter(
            Q(name__icontains=cleaned_query) | Q(bio__icontains=cleaned_query)
        )
    if cleaned_letter:
        authors_qs = authors_qs.filter(name__istartswith=cleaned_letter)

    authors = list(authors_qs.order_by("name"))
    for author in authors:
        author.initials = _author_initials(author.name)

    return {
        "authors": authors,
        "query": cleaned_query,
        "selected_letter": cleaned_letter,
        "alphabet": list("ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
    }


def get_search_suggestions(query: str | None, limit: int = 5) -> dict[str, Any]:
    """Return lightweight JSON autocomplete matches for books, genres, and authors."""
    cleaned = (query or "").strip()
    if len(cleaned) < 2:
        return {"query": cleaned, "books": [], "genres": [], "authors": []}

    bounded_limit = max(1, min(int(limit or 5), 10))
    books_qs = (
        Book.objects.select_related("author", "genre")
        .filter(
            Q(title__icontains=cleaned)
            | Q(author__name__icontains=cleaned)
            | Q(isbn__icontains=cleaned)
        )
        .order_by("-stock", "title")[:bounded_limit]
    )
    genres_qs = (
        Genre.objects.filter(name__icontains=cleaned)
        .annotate(book_count=Count("books", distinct=True))
        .order_by("name")[:2]
    )
    authors_qs = (
        Author.objects.filter(name__icontains=cleaned)
        .annotate(book_count=Count("books", distinct=True))
        .order_by("name")[:2]
    )

    return {
        "query": cleaned,
        "books": [
            {
                "id": book.pk,
                "title": book.title,
                "slug": book.slug,
                "author_name": book.author.name,
                "genre_name": book.genre.name,
                "price": f"{book.price:.2f}",
                "display_cover": book.display_cover,
                "is_in_stock": book.is_in_stock,
                "url": reverse("catalogue:book_detail", kwargs={"slug": book.slug}),
            }
            for book in books_qs
        ],
        "genres": [
            {
                "name": genre.name,
                "slug": genre.slug,
                "book_count": genre.book_count,
                "url": reverse("catalogue:genre_detail", kwargs={"slug": genre.slug}),
            }
            for genre in genres_qs
        ],
        "authors": [
            {
                "id": author.pk,
                "name": author.name,
                "book_count": author.book_count,
                "url": reverse("catalogue:author_detail", kwargs={"author_id": author.pk}),
            }
            for author in authors_qs
        ],
    }


def get_genre_shelf(slug: str, sort_by: str = "newest", user: Any = None) -> dict[str, Any]:
    """Return a Genre (with annotated count) and all its sorted annotated books."""
    genre = get_object_or_404(
        Genre.objects.annotate(book_count=Count("books", distinct=True)),
        slug=slug,
    )
    normalized_sort = _normalize_sort(sort_by)
    books_qs = _apply_book_sort(_annotated_books_queryset().filter(genre=genre), normalized_sort)
    books = attach_pricing_to_books(books_qs, user=user)
    states = get_user_book_states(user, [book.pk for book in books])
    return {
        "genre": genre,
        "books": books,
        "sort_by": normalized_sort,
        "sort_options": SORT_OPTIONS,
        "promo_strip_items": get_storefront_promo_strip(user=user, genre=genre, limit=3),
        **states,
    }


def get_author_profile(author_id: int, sort_by: str = "newest", user: Any = None) -> dict[str, Any]:
    """Return an Author (with bio and book count) and all their sorted annotated books."""
    author = get_object_or_404(
        Author.objects.annotate(book_count=Count("books", distinct=True)),
        pk=author_id,
    )
    normalized_sort = _normalize_sort(sort_by)
    books_qs = _apply_book_sort(_annotated_books_queryset().filter(author=author), normalized_sort)
    books = attach_pricing_to_books(books_qs, user=user)
    states = get_user_book_states(user, [book.pk for book in books])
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
    is_auth = bool(user and getattr(user, "is_authenticated", False))
    recommended_books = get_personalized_recommendations(user, limit=4) if is_auth else []
    attach_pricing_to_books([*featured_books, *recent_books, *recommended_books], user=user)
    book_ids = (
        {book.pk for book in featured_books}
        | {book.pk for book in recent_books}
        | {book.pk for book in recommended_books}
    )
    states = get_user_book_states(user, book_ids)
    return {
        "genres": get_genre_highlights(),
        "featured_books": featured_books,
        "recent_books": recent_books,
        "recommended_books": recommended_books,
        "promo_strip_items": get_storefront_promo_strip(user=user, limit=4),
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
    parsed_min = _parse_decimal(min_price_raw)
    parsed_max = _parse_decimal(max_price_raw)
    price_swapped_notice = ""
    if parsed_min is not None and parsed_max is not None and parsed_min > parsed_max:
        min_price_raw, max_price_raw = max_price_raw, min_price_raw
        price_swapped_notice = (
            f"Adjusted price filter to \u20b9{min_price_raw}\u2013\u20b9{max_price_raw} "
            "so minimum price does not exceed maximum price."
        )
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
    attach_pricing_to_books(page_obj.object_list, user=user)
    states = get_user_book_states(user, [book.pk for book in page_obj.object_list])

    return {
        "page_obj": page_obj,
        "books": page_obj.object_list,
        "total_results": paginator.count,
        "genres": genres,
        "authors": authors,
        "sort_options": SORT_OPTIONS,
        "active_filters": active_filters,
        "price_swapped_notice": price_swapped_notice,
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
