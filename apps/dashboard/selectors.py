"""Read-only queries and reporting aggregations for dashboards and Admin Operations Portal."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Avg, Count, F, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404

from apps.catalogue.models import Author, Book, Genre, Review
from apps.orders.models import Coupon, Offer, Order

from .models import Notification
from .services import ALLOWED_ORDER_TRANSITIONS

User = get_user_model()

ADMIN_PAGE_SIZE = 12
CSV_CHUNK_SIZE = 500
PROMO_USER_SEARCH_PAGE_SIZE = 20


def _build_query_string(**params: str) -> str:
    """Encode non-empty filter parameters for pagination links."""
    cleaned = {k: v for k, v in params.items() if v}
    return urlencode(cleaned)


def get_admin_book(book_id: int) -> Book:
    return get_object_or_404(Book.objects.select_related("author", "genre"), pk=book_id)


def get_admin_overview_context() -> dict[str, Any]:
    """Return KPI metrics, top-selling/rated reports, and low-stock watchlist."""
    non_cancelled_orders = Order.objects.exclude(status=Order.Status.CANCELLED)
    total_revenue = non_cancelled_orders.aggregate(
        total=Coalesce(Sum("total_amount"), Decimal("0.00"))
    )["total"]

    raw_counts = {
        row["status"]: row["count"]
        for row in Order.objects.values("status").annotate(count=Count("id"))
    }
    status_variants = {
        Order.Status.PLACED: "neutral",
        Order.Status.PROCESSING: "warning",
        Order.Status.SHIPPED: "warning",
        Order.Status.DELIVERED: "success",
        Order.Status.CANCELLED: "danger",
    }
    order_status_breakdown = [
        {
            "key": status_key,
            "label": status_label,
            "count": raw_counts.get(status_key, 0),
            "variant": status_variants.get(status_key, "neutral"),
        }
        for status_key, status_label in Order.Status.choices
    ]

    top_selling_books = list(
        Book.objects.select_related("author", "genre")
        .annotate(
            units_sold=Coalesce(
                Sum(
                    "order_items__quantity",
                    filter=~Q(order_items__order__status=Order.Status.CANCELLED),
                ),
                0,
            ),
            revenue_generated=Coalesce(
                Sum(
                    "order_items__sub_total",
                    filter=~Q(order_items__order__status=Order.Status.CANCELLED),
                ),
                Decimal("0.00"),
            ),
        )
        .filter(units_sold__gt=0)
        .order_by("-units_sold", "-revenue_generated", "title")[:8]
    )

    top_rated_books = list(
        Book.objects.select_related("author", "genre")
        .annotate(
            avg_rating=Avg("reviews__rating"),
            review_count=Count("reviews", distinct=True),
        )
        .filter(review_count__gt=0)
        .order_by(F("avg_rating").desc(nulls_last=True), "-review_count", "title")[:8]
    )

    low_stock_watchlist = list(
        Book.objects.select_related("author", "genre")
        .filter(stock__lte=5)
        .order_by("stock", "title")
    )

    total_users = User.objects.count()
    admin_count = User.objects.filter(Q(role=User.Role.ADMIN) | Q(is_superuser=True)).distinct().count()

    return {
        "active_manage_tab": "overview",
        "total_revenue": total_revenue,
        "total_orders": sum(raw_counts.values()),
        "order_status_breakdown": order_status_breakdown,
        "total_books": Book.objects.count(),
        "low_stock_count": Book.objects.filter(stock__gt=0, stock__lte=5).count(),
        "out_of_stock_count": Book.objects.filter(stock=0).count(),
        "total_users": total_users,
        "customer_count": max(0, total_users - admin_count),
        "admin_count": admin_count,
        "top_selling_books": top_selling_books,
        "top_rated_books": top_rated_books,
        "low_stock_watchlist": low_stock_watchlist,
    }


def get_admin_books_context(
    query: str = "",
    genre_slug: str = "",
    stock_filter: str = "all",
    page_number: str | int = 1,
) -> dict[str, Any]:
    """Return filtered, paginated book inventory queryset for Admin Catalogue Management."""
    cleaned_query = (query or "").strip()
    cleaned_genre = (genre_slug or "").strip()
    cleaned_stock = (stock_filter or "all").strip().lower()

    books = Book.objects.select_related("author", "genre").order_by("-created_at", "title")
    if cleaned_query:
        books = books.filter(
            Q(title__icontains=cleaned_query)
            | Q(author__name__icontains=cleaned_query)
            | Q(isbn__icontains=cleaned_query)
            | Q(publisher_name__icontains=cleaned_query)
        )
    if cleaned_genre:
        books = books.filter(genre__slug=cleaned_genre)
    if cleaned_stock == "low":
        books = books.filter(stock__gt=0, stock__lte=5)
    elif cleaned_stock == "out":
        books = books.filter(stock=0)
    elif cleaned_stock == "in":
        books = books.filter(stock__gt=0)

    paginator = Paginator(books, ADMIN_PAGE_SIZE)
    page_obj = paginator.get_page(page_number)

    return {
        "active_manage_tab": "books",
        "page_obj": page_obj,
        "books": page_obj.object_list,
        "genres": list(Genre.objects.order_by("name")),
        "query": cleaned_query,
        "genre_slug": cleaned_genre,
        "stock_filter": cleaned_stock,
        "base_query_string": _build_query_string(
            q=cleaned_query,
            genre=cleaned_genre,
            stock=cleaned_stock if cleaned_stock != "all" else "",
        ),
    }


def _annotate_order_transitions(order: Order) -> Order:
    """Attach valid next status choices to an Order instance for template rendering."""
    allowed_keys = ALLOWED_ORDER_TRANSITIONS.get(order.status, ())
    order.can_admin_cancel = Order.Status.CANCELLED in allowed_keys
    order.allowed_transitions = [
        {"value": key, "label": Order.Status(key).label}
        for key in allowed_keys if key != Order.Status.CANCELLED
    ]
    return order


def get_admin_order_row(order_id: int) -> Order:
    """Fetch a single order with related user, payment, and line items for partial swaps."""
    order = get_object_or_404(
        Order.objects.select_related("user", "payment").prefetch_related("items__book"),
        pk=order_id,
    )
    return _annotate_order_transitions(order)


def get_admin_orders_context(
    status_filter: str = "ALL",
    query: str = "",
    page_number: str | int = 1,
) -> dict[str, Any]:
    """Return filtered, paginated order list for Admin Order Operations."""
    cleaned_status = (status_filter or "ALL").strip().upper()
    cleaned_query = (query or "").strip()

    orders = (
        Order.objects.select_related("user", "payment")
        .prefetch_related("items__book")
        .order_by("-order_date")
    )
    if cleaned_status in Order.Status.values:
        orders = orders.filter(status=cleaned_status)
    else:
        cleaned_status = "ALL"

    if cleaned_query:
        q_filter = (
            Q(user__username__icontains=cleaned_query)
            | Q(user__email__icontains=cleaned_query)
            | Q(user__first_name__icontains=cleaned_query)
            | Q(user__last_name__icontains=cleaned_query)
        )
        if cleaned_query.isdigit():
            q_filter |= Q(pk=int(cleaned_query))
        orders = orders.filter(q_filter)

    paginator = Paginator(orders, ADMIN_PAGE_SIZE)
    page_obj = paginator.get_page(page_number)
    for order in page_obj.object_list:
        _annotate_order_transitions(order)

    return {
        "active_manage_tab": "orders",
        "page_obj": page_obj,
        "orders": page_obj.object_list,
        "status_filter": cleaned_status,
        "status_choices": Order.Status.choices,
        "query": cleaned_query,
        "base_query_string": _build_query_string(
            status=cleaned_status if cleaned_status != "ALL" else "",
            q=cleaned_query,
        ),
    }


def get_admin_user_row(user_id: int) -> Any:
    """Fetch one user annotated with order and reading progress counts."""
    return get_object_or_404(
        User.objects.annotate(
            order_count=Count("orders", distinct=True),
            reading_count=Count(
                "reading_list_items",
                filter=Q(reading_list_items__status="READING"),
                distinct=True,
            ),
            completed_count=Count(
                "reading_list_items",
                filter=Q(reading_list_items__status="COMPLETED"),
                distinct=True,
            ),
        ),
        pk=user_id,
    )


def get_admin_users_context(
    query: str = "",
    role_filter: str = "ALL",
    page_number: str | int = 1,
) -> dict[str, Any]:
    """Return paginated users annotated with order counts and reading progress."""
    cleaned_query = (query or "").strip()
    cleaned_role = (role_filter or "ALL").strip().upper()

    users = (
        User.objects.annotate(
            order_count=Count("orders", distinct=True),
            reading_count=Count(
                "reading_list_items",
                filter=Q(reading_list_items__status="READING"),
                distinct=True,
            ),
            completed_count=Count(
                "reading_list_items",
                filter=Q(reading_list_items__status="COMPLETED"),
                distinct=True,
            ),
        )
        .order_by("-date_joined", "username")
    )
    if cleaned_role == User.Role.ADMIN:
        users = users.filter(Q(role=User.Role.ADMIN) | Q(is_superuser=True))
    elif cleaned_role == User.Role.CUSTOMER:
        users = users.filter(role=User.Role.CUSTOMER, is_superuser=False)
    else:
        cleaned_role = "ALL"

    if cleaned_query:
        users = users.filter(
            Q(username__icontains=cleaned_query)
            | Q(email__icontains=cleaned_query)
            | Q(first_name__icontains=cleaned_query)
            | Q(last_name__icontains=cleaned_query)
        )

    paginator = Paginator(users, ADMIN_PAGE_SIZE)
    page_obj = paginator.get_page(page_number)

    return {
        "active_manage_tab": "users",
        "page_obj": page_obj,
        "users": page_obj.object_list,
        "role_filter": cleaned_role,
        "query": cleaned_query,
        "base_query_string": _build_query_string(
            role=cleaned_role if cleaned_role != "ALL" else "",
            q=cleaned_query,
        ),
    }


def get_admin_genre_row(genre_id: int) -> Genre:
    """Fetch one genre annotated with assigned book count for partial swaps."""
    return get_object_or_404(
        Genre.objects.annotate(book_count=Count("books", distinct=True)),
        pk=genre_id,
    )


def get_admin_genres_context(query: str = "", page_number: str | int = 1) -> dict[str, Any]:
    """Return filtered, paginated genres annotated with book counts for Admin Taxonomy."""
    cleaned_query = (query or "").strip()
    genres = Genre.objects.annotate(book_count=Count("books", distinct=True)).order_by("name")
    if cleaned_query:
        genres = genres.filter(
            Q(name__icontains=cleaned_query) | Q(description__icontains=cleaned_query)
        )
    paginator = Paginator(genres, ADMIN_PAGE_SIZE)
    page_obj = paginator.get_page(page_number)
    return {
        "active_manage_tab": "genres",
        "page_obj": page_obj,
        "genres": page_obj.object_list,
        "query": cleaned_query,
        "base_query_string": _build_query_string(q=cleaned_query),
    }


def get_admin_author_row(author_id: int) -> Author:
    """Fetch one author annotated with assigned book count for partial swaps."""
    return get_object_or_404(
        Author.objects.annotate(book_count=Count("books", distinct=True)),
        pk=author_id,
    )


def get_admin_authors_context(query: str = "", page_number: str | int = 1) -> dict[str, Any]:
    """Return filtered, paginated authors annotated with book counts for Admin Taxonomy."""
    cleaned_query = (query or "").strip()
    authors = Author.objects.annotate(book_count=Count("books", distinct=True)).order_by("name")
    if cleaned_query:
        authors = authors.filter(
            Q(name__icontains=cleaned_query) | Q(bio__icontains=cleaned_query)
        )
    paginator = Paginator(authors, ADMIN_PAGE_SIZE)
    page_obj = paginator.get_page(page_number)
    return {
        "active_manage_tab": "authors",
        "page_obj": page_obj,
        "authors": page_obj.object_list,
        "query": cleaned_query,
        "base_query_string": _build_query_string(q=cleaned_query),
    }


def _safe_csv_cell(value: Any) -> Any:
    """Neutralize spreadsheet formula injection while preserving numbers and plain text."""
    if isinstance(value, str) and value:
        stripped = value.lstrip(" ")
        if value[0] in {"=", "+", "-", "@", "\t", "\r"} or (stripped and stripped[0] in {"=", "+", "-", "@", "\t", "\r"}):
            return f"'{value}"
    return value


def _iter_orders_csv_rows() -> Iterator[list[Any]]:
    orders = (
        Order.objects.select_related("user", "payment")
        .annotate(items_count=Coalesce(Sum("items__quantity"), 0))
        .order_by("-order_date", "-pk")
        .iterator(chunk_size=CSV_CHUNK_SIZE)
    )
    for order in orders:
        yield [
            order.pk,
            order.order_date.strftime("%Y-%m-%d %H:%M"),
            _safe_csv_cell(order.customer_name),
            _safe_csv_cell(order.customer_email),
            order.get_status_display(),
            order.get_payment_method_display(),
            order.payment.get_status_display() if hasattr(order, "payment") else "N/A",
            order.items_count,
            f"{order.total_amount:.2f}",
        ]


def _iter_inventory_csv_rows() -> Iterator[list[Any]]:
    books = (
        Book.objects.select_related("author", "genre")
        .order_by("stock", "title", "pk")
        .iterator(chunk_size=CSV_CHUNK_SIZE)
    )
    for book in books:
        availability = (
            "Out of Stock"
            if book.stock == 0
            else ("Low Stock" if book.is_low_stock else "In Stock")
        )
        yield [
            book.pk,
            _safe_csv_cell(book.title),
            _safe_csv_cell(book.author.name),
            _safe_csv_cell(book.genre.name),
            book.isbn,
            f"{book.price:.2f}",
            book.stock,
            availability,
        ]


def _iter_sales_csv_rows() -> Iterator[list[Any]]:
    reviews = Review.objects.filter(book_id=OuterRef("pk")).values("book_id").annotate(
        average=Avg("rating"), count=Count("pk")
    )
    books = (
        Book.objects.select_related("author", "genre")
        .annotate(
            units_sold=Coalesce(
                Sum(
                    "order_items__quantity",
                    filter=~Q(order_items__order__status=Order.Status.CANCELLED),
                ),
                0,
            ),
            revenue_generated=Coalesce(
                Sum(
                    "order_items__sub_total",
                    filter=~Q(order_items__order__status=Order.Status.CANCELLED),
                ),
                Decimal("0.00"),
            ),
            avg_rating=Subquery(reviews.values("average")),
            review_count=Coalesce(Subquery(reviews.values("count")), 0),
        )
        .order_by("-units_sold", "-revenue_generated", "title", "pk")
        .iterator(chunk_size=CSV_CHUNK_SIZE)
    )
    for book in books:
        yield [
            book.pk,
            _safe_csv_cell(book.title),
            _safe_csv_cell(book.author.name),
            _safe_csv_cell(book.genre.name),
            book.stock,
            book.units_sold,
            f"{book.revenue_generated:.2f}",
            f"{book.avg_rating:.2f}" if book.avg_rating is not None else "0.00",
            book.review_count,
        ]


def build_csv_report(report_type: str) -> tuple[str, list[str], Iterator[list[Any]]]:
    """Validate report type and return filename, headers, and lazy chunked row iterator."""
    cleaned_type = (report_type or "orders").strip().lower()

    if cleaned_type == "orders":
        headers = [
            "Order ID",
            "Order Date",
            "Customer",
            "Email",
            "Status",
            "Payment Method",
            "Payment Status",
            "Total Items",
            "Total Amount (INR)",
        ]
        return "archival-books-orders-report.csv", headers, _iter_orders_csv_rows()

    if cleaned_type == "inventory":
        headers = [
            "Book ID",
            "Title",
            "Author",
            "Genre",
            "ISBN",
            "Price (INR)",
            "Stock",
            "Availability",
        ]
        return "archival-books-inventory-report.csv", headers, _iter_inventory_csv_rows()

    if cleaned_type == "sales":
        headers = [
            "Book ID",
            "Title",
            "Author",
            "Genre",
            "Current Stock",
            "Units Sold",
            "Simulated gross merchandise before coupons (INR)",
            "Average Rating",
            "Review Count",
        ]
        return "archival-books-sales-report.csv", headers, _iter_sales_csv_rows()

    raise ValidationError("Invalid report type requested. Choose orders, inventory, or sales.")


def get_styleguide_preview_context() -> dict:
    """Provide static sample objects for the Thread 1 UI Styleguide & Component Preview."""
    sample_books = [
        {
            "title": "The Pragmatic Programmer",
            "slug": "the-pragmatic-programmer",
            "author": {"name": "David Thomas & Andrew Hunt"},
            "genre": {"name": "Programming"},
            "price": Decimal("699.00"),
            "stock": 14,
            "is_in_stock": True,
            "is_low_stock": False,
            "avg_rating": 4.8,
            "review_count": 42,
            "display_cover": "",
            "spine_label": "PP",
        },
        {
            "title": "Designing Data-Intensive Applications",
            "slug": "designing-data-intensive-applications",
            "author": {"name": "Martin Kleppmann"},
            "genre": {"name": "Systems"},
            "price": Decimal("1249.00"),
            "stock": 3,
            "is_in_stock": True,
            "is_low_stock": True,
            "avg_rating": 4.9,
            "review_count": 87,
            "display_cover": "",
            "spine_label": "DDIA",
        },
        {
            "title": "The Shadow of the Wind",
            "slug": "the-shadow-of-the-wind",
            "author": {"name": "Carlos Ruiz Zafon"},
            "genre": {"name": "Fiction"},
            "price": Decimal("450.00"),
            "stock": 0,
            "is_in_stock": False,
            "is_low_stock": False,
            "avg_rating": 4.5,
            "review_count": 19,
            "display_cover": "",
            "spine_label": "SW",
        },
    ]

    color_tokens = [
        {"name": "--bg-canvas", "hex": "#FAF7F2", "role": "Warm archival paper background", "swatch_class": "swatch-canvas"},
        {"name": "--bg-surface", "hex": "#FFFFFF", "role": "Card & elevated surface", "swatch_class": "swatch-surface"},
        {"name": "--bg-subtle", "hex": "#F1ECE1", "role": "Secondary panel & table header", "swatch_class": "swatch-subtle"},
        {"name": "--text-primary", "hex": "#1C1917", "role": "Deep archival ink body text", "swatch_class": "swatch-ink"},
        {"name": "--text-secondary", "hex": "#57534E", "role": "Supporting copy & authors", "swatch_class": "swatch-secondary"},
        {"name": "--accent-primary", "hex": "#1E4D3B", "role": "British racing green primary CTA", "swatch_class": "swatch-accent-primary"},
        {"name": "--accent-secondary", "hex": "#B45309", "role": "Burnt amber editorial highlight", "swatch_class": "swatch-accent-secondary"},
        {"name": "--rating-star", "hex": "#D97706", "role": "Star rating fill", "swatch_class": "swatch-rating"},
    ]

    return {
        "sample_books": sample_books,
        "color_tokens": color_tokens,
    }


def get_admin_promotions_context(
    tab: str | None = None,
    offer_page: str | int = 1,
    coupon_page: str | int = 1,
) -> dict[str, Any]:
    """Return independently paginated Offers and Coupons with targeted-user counts."""
    offers_qs = (
        Offer.objects.select_related("genre", "book")
        .annotate(allowed_user_count=Count("allowed_users", distinct=True))
        .order_by("-created_at", "title", "pk")
    )
    coupons_qs = (
        Coupon.objects.annotate(allowed_user_count=Count("allowed_users", distinct=True))
        .order_by("-created_at", "code", "pk")
    )
    offers_page_obj = Paginator(offers_qs, ADMIN_PAGE_SIZE).get_page(offer_page)
    coupons_page_obj = Paginator(coupons_qs, ADMIN_PAGE_SIZE).get_page(coupon_page)
    promo_tab = "coupons" if tab == "coupons" else "offers"
    return {
        "offers": offers_page_obj.object_list,
        "offers_page_obj": offers_page_obj,
        "offers_base_query": _build_query_string(
            tab=promo_tab,
            coupon_page=str(coupons_page_obj.number) if coupons_page_obj.number > 1 else "",
        ),
        "coupons": coupons_page_obj.object_list,
        "coupons_page_obj": coupons_page_obj,
        "coupons_base_query": _build_query_string(
            tab=promo_tab,
            offer_page=str(offers_page_obj.number) if offers_page_obj.number > 1 else "",
        ),
        "promo_tab": promo_tab,
        "active_manage_tab": "promotions",
    }


def search_promo_target_users(query: str = "", page_number: str | int = 1) -> dict[str, Any]:
    """Return a bounded page of active users matching a promotion targeting query."""
    cleaned = (query or "").strip()
    qs = User.objects.filter(is_active=True).only("id", "username", "first_name", "last_name", "email").order_by("username", "pk")
    if cleaned:
        qs = qs.filter(
            Q(username__icontains=cleaned)
            | Q(email__icontains=cleaned)
            | Q(first_name__icontains=cleaned)
            | Q(last_name__icontains=cleaned)
        )
    page_obj = Paginator(qs, PROMO_USER_SEARCH_PAGE_SIZE).get_page(page_number)
    return {
        "results": [
            {
                "id": u.pk,
                "username": u.username,
                "display_name": u.display_name,
                "email": u.email,
            }
            for u in page_obj.object_list
        ],
        "page": page_obj.number,
        "has_next": page_obj.has_next(),
        "total": page_obj.paginator.count,
    }


def get_admin_offer_row(offer_id: int) -> Offer:
    """Fetch a single Offer with related genre, book, count, and allowed users."""
    queryset = (
        Offer.objects.select_related("genre", "book")
        .annotate(allowed_user_count=Count("allowed_users", distinct=True))
        .prefetch_related("allowed_users")
    )
    return get_object_or_404(queryset, pk=offer_id)


def get_admin_coupon_row(coupon_id: int) -> Coupon:
    """Fetch a single Coupon with target count and prefetched allowed users."""
    queryset = (
        Coupon.objects.annotate(allowed_user_count=Count("allowed_users", distinct=True))
        .prefetch_related("allowed_users")
    )
    return get_object_or_404(queryset, pk=coupon_id)


def notification_history(user, page=1):
    notices = Notification.objects.filter(user=user).order_by("-created_at", "-pk")
    return Paginator(notices, 20).get_page(page)


def bell_context(user):
    notices = Notification.objects.filter(user=user).order_by("-created_at", "-pk")
    return {"unread_notification_count": notices.filter(is_read=False).count(), "recent_notifications": list(notices[:8])}
