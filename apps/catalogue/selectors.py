"""Read-only queries, search/filter pipelines, and shelf selectors for the catalogue."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Avg, Case, Count, Exists, F, FloatField, OuterRef, Q, QuerySet, Subquery, Value, When
from django.db.models.functions import Cast, Coalesce, Least
from django.http import QueryDict
from django.shortcuts import get_object_or_404
from django.urls import reverse

from apps.orders.models import Order, OrderItem
from apps.orders.selectors import (
    attach_pricing_to_books,
    build_pricing_context,
    delivered_paid_orders_q,
    get_active_offers_for_user,
    get_storefront_promo_strip,
    with_effective_paise,
)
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
GENRES_PER_PAGE = 12
AUTHORS_PER_PAGE = 24
REVIEWS_PER_PAGE = 10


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
        return queryset.order_by("effective_paise", "title", "pk")
    if normalized == "price_desc":
        return queryset.order_by("-effective_paise", "title", "pk")
    if normalized == "rating":
        return queryset.order_by(
            F("avg_rating").desc(nulls_last=True),
            "-review_count",
            "-created_at",
            "title",
            "pk",
        )
    return queryset.order_by("-created_at", "-id")


def _parse_decimal(value: Any) -> Decimal | None:
    """Safely parse a non-empty price value into a Decimal."""
    if value is None or value == "":
        return None
    try:
        parsed = Decimal(str(value).strip())
        return parsed if parsed.is_finite() and 0 <= parsed <= Decimal("100000000") else None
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
            "pk",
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
    *, user=None, active_offers=None,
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

    if parsed_min is not None or parsed_max is not None or sort_by in {"price_asc", "price_desc"}:
        offers = active_offers if active_offers is not None else get_active_offers_for_user(user)
        qs = with_effective_paise(qs, offers)
    if parsed_min is not None:
        qs = qs.filter(effective_paise__gte=int((parsed_min * 100).to_integral_value(rounding="ROUND_CEILING")))
    if parsed_max is not None:
        qs = qs.filter(effective_paise__lte=int(parsed_max * 100))

    if _parse_bool(in_stock_only):
        qs = qs.filter(stock__gt=0)

    return _apply_book_sort(qs, sort_by)


def get_book_detail_with_related(slug: str, user: Any = None, *, review_page: str | int = 1) -> dict[str, Any]:
    """Return an annotated Book, paginated verified reviews, related books, and user states."""
    book = get_object_or_404(_annotated_books_queryset(), slug=slug)
    purchased_subquery = OrderItem.objects.filter(
        delivered_paid_orders_q("order__"),
        book=book,
        order__user_id=OuterRef("user_id"),
    )
    completed_subquery = ReadingList.objects.filter(
        book=book,
        user_id=OuterRef("user_id"),
        status=ReadingList.Status.COMPLETED,
    )
    reviews_qs = (
        book.reviews.select_related("user")
        .annotate(
            is_verified_buyer=Exists(purchased_subquery),
            marked_as_read=Exists(completed_subquery),
        )
        .order_by("-created_at", "-pk")
    )
    reviews_page_obj = Paginator(reviews_qs, REVIEWS_PER_PAGE).get_page(review_page)
    more_by_author = list(
        _annotated_books_queryset()
        .filter(author=book.author)
        .exclude(pk=book.pk)
        .order_by(F("avg_rating").desc(nulls_last=True), "-created_at", "title", "pk")[:4]
    )
    author_book_ids = {b.pk for b in more_by_author}
    related_books = list(
        _annotated_books_queryset()
        .filter(genre=book.genre)
        .exclude(pk__in={book.pk, *author_book_ids})
        .order_by(F("avg_rating").desc(nulls_last=True), "-created_at", "title", "pk")[:4]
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
        "reviews": reviews_page_obj.object_list,
        "reviews_page_obj": reviews_page_obj,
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
    """Return deterministic, SQL-ranked book recommendations with reason tags."""
    if not user or not getattr(user, "is_authenticated", False):
        fallback = list(
            _annotated_books_queryset().order_by(
                F("avg_rating").desc(nulls_last=True),
                "-review_count",
                "-stock",
                "title",
                "pk",
            )[:limit]
        )
        for book in fallback:
            book.recommendation_reason = (
                "Top-rated edition across our shelves"
                if book.avg_rating
                else "Curated archival pick"
            )
        return fallback

    excluded_shelf = ReadingList.objects.filter(
        user=user,
        book_id=OuterRef("pk"),
        status__in=(ReadingList.Status.COMPLETED, ReadingList.Status.READING),
    )
    excluded_owned = OrderItem.objects.filter(
        order__user=user,
        book_id=OuterRef("pk"),
    ).exclude(order__status=Order.Status.CANCELLED)

    fav_genre = user.favorite_genres.through.objects.filter(user_id=user.pk, genre_id=OuterRef("genre_id"))
    high_rated_genre = Review.objects.filter(user=user, rating__gte=4, book__genre_id=OuterRef("genre_id"))
    completed_genre = ReadingList.objects.filter(
        user=user, status=ReadingList.Status.COMPLETED, book__genre_id=OuterRef("genre_id"),
    )
    wishlist_genre = Wishlist.objects.filter(user=user, book__genre_id=OuterRef("genre_id"))

    signal_expr = (
        Case(When(Exists(fav_genre), then=Value(4.0)), default=Value(0.0), output_field=FloatField())
        + Case(When(Exists(high_rated_genre), then=Value(3.0)), default=Value(0.0), output_field=FloatField())
        + Case(When(Exists(completed_genre), then=Value(2.5)), default=Value(0.0), output_field=FloatField())
        + Case(When(Exists(wishlist_genre), then=Value(2.0)), default=Value(0.0), output_field=FloatField())
    )
    stock_bonus = Case(When(stock__gt=0, then=Value(0.2)), default=Value(0.0), output_field=FloatField())
    avg_expr = Coalesce(Cast(F("avg_rating"), FloatField()), Value(0.0), output_field=FloatField())
    review_bonus = Cast(Least(F("review_count"), Value(10)), FloatField()) * Value(0.05)

    recs = list(
        _annotated_books_queryset()
        .filter(~Exists(excluded_shelf), ~Exists(excluded_owned))
        .annotate(
            has_fav_genre=Exists(fav_genre),
            has_high_rated_genre=Exists(high_rated_genre),
            has_completed_genre=Exists(completed_genre),
            has_wishlist_genre=Exists(wishlist_genre),
            rec_avg=avg_expr,
            rec_score=signal_expr + avg_expr + review_bonus + stock_bonus,
        )
        .order_by("-rec_score", "-rec_avg", "-review_count", "title", "pk")[:limit]
    )
    for book in recs:
        if book.has_fav_genre:
            book.recommendation_reason = f"Matches your favorite genre: {book.genre.name}"
        elif book.has_high_rated_genre:
            book.recommendation_reason = f"Because you highly rated books in {book.genre.name}"
        elif book.has_completed_genre:
            book.recommendation_reason = f"Because you enjoyed books in {book.genre.name}"
        elif book.has_wishlist_genre:
            book.recommendation_reason = f"Inspired by your wishlist in {book.genre.name}"
        else:
            book.recommendation_reason = (
                "Top-rated edition across our shelves" if book.avg_rating else "Curated archival pick"
            )
    return recs


def _author_initials(name: str) -> str:
    """Return 1-2 uppercase initials for an author's editorial monogram."""
    parts = [p for p in str(name or "").replace(".", " ").split() if p]
    if len(parts) >= 2:
        return f"{parts[0][0]}{parts[-1][0]}".upper()
    if parts:
        return parts[0][:2].upper()
    return "AU"


def get_genres_directory_context(query: str | None = None, page_number: str | int = 1) -> dict[str, Any]:
    """Return paginated genres with counts, avg ratings, and SQL-bounded top 3 books each."""
    cleaned_query = (query or "").strip()
    genres_qs = (
        Genre.objects.annotate(
            book_count=Count("books", distinct=True),
            avg_rating=Avg("books__reviews__rating"),
        )
        .filter(book_count__gt=0)
        .order_by("name", "pk")
    )
    if cleaned_query:
        genres_qs = genres_qs.filter(
            Q(name__icontains=cleaned_query) | Q(description__icontains=cleaned_query)
        )

    page_obj = Paginator(genres_qs, GENRES_PER_PAGE).get_page(page_number)
    genres = list(page_obj.object_list)
    genre_ids = [genre.pk for genre in genres]
    top_by_genre: dict[int, list[Book]] = defaultdict(list)
    if genre_ids:
        top_pks = (
            Book.objects.filter(genre_id=OuterRef("genre_id"))
            .annotate(avg_rating=Avg("reviews__rating"))
            .order_by(F("avg_rating").desc(nulls_last=True), "-created_at", "title", "pk")
            .values("pk")[:3]
        )
        top_books = (
            Book.objects.select_related("author", "genre")
            .filter(genre_id__in=genre_ids, pk__in=Subquery(top_pks))
            .annotate(avg_rating=Avg("reviews__rating"))
            .order_by("genre_id", F("avg_rating").desc(nulls_last=True), "-created_at", "title", "pk")
        )
        for book in top_books:
            if len(top_by_genre[book.genre_id]) < 3:
                top_by_genre[book.genre_id].append(book)
    for genre in genres:
        genre.top_books = top_by_genre[genre.pk]

    base_query_string = urlencode({"q": cleaned_query}) if cleaned_query else ""
    return {
        "genres": genres,
        "page_obj": page_obj,
        "query": cleaned_query,
        "base_query_string": base_query_string,
    }


def get_all_genres_directory(query: str | None = None, page_number: str | int = 1) -> list[Genre]:
    """Return a bounded page of genres annotated with counts, ratings, and top 3 books."""
    return get_genres_directory_context(query=query, page_number=page_number)["genres"]


def get_all_authors_directory(
    query: str | None = None,
    letter: str | None = None,
    page_number: str | int = 1,
) -> dict[str, Any]:
    """Return paginated authors annotated with book count & avg rating."""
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

    page_obj = Paginator(authors_qs.order_by("name", "pk"), AUTHORS_PER_PAGE).get_page(page_number)
    authors = list(page_obj.object_list)
    for author in authors:
        author.initials = _author_initials(author.name)

    params = {k: v for k, v in (("q", cleaned_query), ("letter", cleaned_letter)) if v}
    return {
        "authors": authors,
        "page_obj": page_obj,
        "base_query_string": urlencode(params),
        "query": cleaned_query,
        "selected_letter": cleaned_letter,
        "alphabet": list("ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
    }


def get_search_suggestions(query: str | None, limit: int = 5, *, user=None) -> dict[str, Any]:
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
                "price": f"{book.pricing['effective_price']:.2f}",
                "display_cover": book.display_cover,
                "is_in_stock": book.is_in_stock,
                "url": reverse("catalogue:book_detail", kwargs={"slug": book.slug}),
            }
            for book in attach_pricing_to_books(books_qs, user=user)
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


def get_genre_shelf(
    slug: str,
    sort_by: str = "newest",
    user: Any = None,
    page_number: str | int = 1,
) -> dict[str, Any]:
    """Return a Genre and a paginated slice of its sorted, priced books."""
    genre = get_object_or_404(
        Genre.objects.annotate(book_count=Count("books", distinct=True)),
        slug=slug,
    )
    normalized_sort = _normalize_sort(sort_by)
    pricing_ctx = build_pricing_context(user=user)
    books_qs = _annotated_books_queryset().filter(genre=genre)
    if normalized_sort in {"price_asc", "price_desc"}:
        books_qs = with_effective_paise(books_qs, pricing_ctx.active_offers)
    page_obj = Paginator(_apply_book_sort(books_qs, normalized_sort), BOOKS_PER_PAGE).get_page(page_number)
    books = attach_pricing_to_books(
        page_obj.object_list, user=user, active_offers=pricing_ctx.active_offers, user_ctx=pricing_ctx.user_ctx,
    )
    states = get_user_book_states(user, [book.pk for book in books])
    return {
        "genre": genre,
        "books": books,
        "page_obj": page_obj,
        "base_query_string": urlencode({"sort": normalized_sort}) if normalized_sort != "newest" else "",
        "sort_by": normalized_sort,
        "sort_options": SORT_OPTIONS,
        "promo_strip_items": get_storefront_promo_strip(
            user=user, genre=genre, limit=3,
            active_offers=pricing_ctx.active_offers, user_ctx=pricing_ctx.user_ctx,
        ),
        **states,
    }


def get_author_profile(
    author_id: int,
    sort_by: str = "newest",
    user: Any = None,
    page_number: str | int = 1,
) -> dict[str, Any]:
    """Return an Author profile and a paginated slice of their sorted, priced books."""
    author = get_object_or_404(
        Author.objects.annotate(book_count=Count("books", distinct=True)),
        pk=author_id,
    )
    normalized_sort = _normalize_sort(sort_by)
    offers = get_active_offers_for_user(user)
    books_qs = _annotated_books_queryset().filter(author=author)
    if normalized_sort in {"price_asc", "price_desc"}:
        books_qs = with_effective_paise(books_qs, offers)
    page_obj = Paginator(_apply_book_sort(books_qs, normalized_sort), BOOKS_PER_PAGE).get_page(page_number)
    books = attach_pricing_to_books(page_obj.object_list, user=user, active_offers=offers)
    states = get_user_book_states(user, [book.pk for book in books])
    return {
        "author": author,
        "books": books,
        "page_obj": page_obj,
        "base_query_string": urlencode({"sort": normalized_sort}) if normalized_sort != "newest" else "",
        "sort_by": normalized_sort,
        "sort_options": SORT_OPTIONS,
        **states,
    }


def get_storefront_home_context(user: Any = None) -> dict[str, Any]:
    """Build context for the Storefront Home page with one request-local pricing context."""
    featured_books = list(get_featured_books(limit=8))
    recent_books = list(get_recent_books(limit=8))
    is_auth = bool(user and getattr(user, "is_authenticated", False))
    recommended_books = get_personalized_recommendations(user, limit=4) if is_auth else []
    pricing_ctx = build_pricing_context(user=user)
    attach_pricing_to_books(
        [*featured_books, *recent_books, *recommended_books],
        user=user,
        active_offers=pricing_ctx.active_offers,
        user_ctx=pricing_ctx.user_ctx,
    )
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
        "promo_strip_items": get_storefront_promo_strip(
            user=user, limit=4, active_offers=pricing_ctx.active_offers, user_ctx=pricing_ctx.user_ctx,
        ),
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

    offers = get_active_offers_for_user(user)
    books_qs = search_and_filter_books(
        user=user, active_offers=offers,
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
    attach_pricing_to_books(page_obj.object_list, user=user, active_offers=offers)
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
