"""Thin HTTP controllers (<25 lines each) for notifications and Admin Operations Portal."""

from __future__ import annotations

from datetime import timedelta
import csv
import logging
from typing import Any

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST, require_safe

from apps.catalogue.models import Author, Book, Genre
from apps.core.http import get_validation_error_message, is_ajax_request, render_partial_response
from apps.core.idempotency import single_submission
from apps.core.ratelimit import rate_limit
from apps.orders.models import Coupon, Offer, Order

from .context_processors import notification_bell
from .decorators import admin_role_required
from .forms import AdminAuthorForm, AdminBookForm, AdminCouponForm, AdminGenreForm, AdminOfferForm, AdminUserEditForm
from .selectors import (
    build_csv_report,
    notification_history,
    get_admin_book,
    get_admin_author_row,
    get_admin_authors_context,
    get_admin_books_context,
    get_admin_coupon_row,
    get_admin_genre_row,
    get_admin_genres_context,
    get_admin_offer_row,
    get_admin_order_row,
    get_admin_orders_context,
    get_admin_overview_context,
    get_admin_promotions_context,
    get_admin_user_row,
    get_admin_users_context,
    get_styleguide_preview_context,
    search_promo_target_users,
)
from .services import (
    adjust_book_stock,
    delete_author_from_admin,
    delete_book_from_admin,
    delete_coupon_from_admin,
    delete_genre_from_admin,
    delete_offer_from_admin,
    delete_user_from_admin,
    mark_all_notifications_read,
    mark_notification_read,
    save_author_from_admin,
    save_book_from_admin,
    save_coupon_from_admin,
    save_genre_from_admin,
    save_offer_from_admin,
    toggle_coupon_active,
    toggle_offer_active,
    toggle_user_role,
    update_order_status,
    update_user_from_admin,
)

User = get_user_model()


def _bell_response(request: HttpRequest, toast: str, *, variant: str = "success") -> HttpResponse:
    """Return updated notification bell partial for AJAX or safe redirect."""
    if is_ajax_request(request):
        ctx = {**notification_bell(request), "bell_open": False}
        return render_partial_response(request, "components/_notification_bell.html", ctx, toast=toast, variant=variant)
    (messages.info if variant == "info" else messages.success)(request, toast)
    referer = (request.META.get("HTTP_REFERER") or "").strip()
    if referer and url_has_allowed_host_and_scheme(referer, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(referer)
    return redirect("catalogue:home")


def _save_book_post(request: HttpRequest, form: AdminBookForm, book: Book | None) -> HttpResponse:
    """Persist validated AdminBookForm with idempotency protection."""
    if form.is_valid():
        saved = save_book_from_admin(form.cleaned_data, book_id=book.pk if book else None, actor=request.user)
        action = "updated" if book else "added to the catalogue"
        messages.success(request, f'"{saved.title}" was {action}.')
        return redirect("dashboard:manage_books")
    messages.error(request, "Please correct the highlighted book details.")
    return render(request, "dashboard/manage_book_form.html", {"form": form, "book": book, "active_manage_tab": "books"})


def _stock_swap_response(request: HttpRequest, book: Book, toast: str, *, variant: str = "success", status: int = 200) -> HttpResponse:
    """Return swapped watchlist/book row partial for AJAX or PRG redirect."""
    partial_mode = request.POST.get("partial_mode", "books")
    if is_ajax_request(request):
        template = "dashboard/_watchlist_row.html" if partial_mode == "watchlist" else "dashboard/_manage_book_row.html"
        return render_partial_response(request, template, {"book": book}, toast=toast, variant=variant, status=status)
    (messages.error if variant == "danger" else messages.info if variant == "info" else messages.success)(request, toast)
    return redirect("dashboard:manage_overview" if partial_mode == "watchlist" else "dashboard:manage_books")


def _order_row_response(request: HttpRequest, order_id: int, toast: str, *, variant: str = "success", status: int = 200) -> HttpResponse:
    """Return swapped order row partial for AJAX or PRG redirect."""
    if is_ajax_request(request):
        order = get_admin_order_row(order_id)
        return render_partial_response(request, "dashboard/_manage_order_row.html", {"order": order}, toast=toast, variant=variant, status=status)
    (messages.error if variant == "danger" else messages.info if variant == "info" else messages.success)(request, toast)
    return redirect("dashboard:manage_orders")


def _user_row_response(request: HttpRequest, user_id: int, toast: str, *, variant: str = "success", status: int = 200) -> HttpResponse:
    """Return swapped user row partial for AJAX or PRG redirect."""
    if is_ajax_request(request):
        managed_user = get_admin_user_row(user_id)
        return render_partial_response(request, "dashboard/_manage_user_row.html", {"managed_user": managed_user}, toast=toast, variant=variant, status=status)
    if toast:
        (messages.error if variant == "danger" else messages.info if variant == "info" else messages.success)(request, toast)
    return redirect("dashboard:manage_users")


def _user_edit_post(request: HttpRequest, managed_user: Any, form: AdminUserEditForm) -> HttpResponse:
    """Validate and save user edit form with idempotency and AJAX partial support."""
    if form.is_valid():
        try:
            updated = update_user_from_admin(request.user, managed_user.pk, form.cleaned_data)
            return _user_row_response(request, updated.pk, f"Updated account for {updated.display_name}.")
        except ValidationError as exc:
            err_msg = get_validation_error_message(exc)
            form.add_error(None, err_msg)
            toast = err_msg
    else:
        toast = "Please correct the highlighted user fields."
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_user_edit_row.html", {"managed_user": managed_user, "form": form}, toast=toast, variant="danger", status=422)
    messages.error(request, toast)
    return render(request, "dashboard/manage_user_edit.html", {"managed_user": managed_user, "form": form, "active_manage_tab": "users"})


def styleguide_home(request: HttpRequest) -> HttpResponse:
    """Render the UI Styleguide when DEBUG=True or for authenticated admins."""
    if settings.DEBUG:
        return render(request, "dashboard/styleguide.html", get_styleguide_preview_context())
    return admin_role_required(
        lambda req: render(req, "dashboard/styleguide.html", get_styleguide_preview_context())
    )(request)


@login_required
@require_POST
@rate_limit("mark_notifications_read", limit=60, window_seconds=60)
@single_submission
def mark_notifications_read_view(request: HttpRequest) -> HttpResponse:
    """Mark one or all unread notifications for the authenticated user as read."""
    notif_id = request.POST.get("notification_id", "").strip()
    mark_all = request.POST.get("mark_all") == "1"
    if not mark_all and notif_id.isascii() and notif_id.isdigit() and 0 < len(notif_id) <= 18 and int(notif_id):
        mark_notification_read(request.user, int(notif_id))
        return _bell_response(request, "Notification marked as read.")
    if not mark_all or "notification_id" in request.POST:
        return JsonResponse({"error": "Select a notification or explicitly mark all as read."}, status=400)
    mark_all_notifications_read(request.user)
    return _bell_response(request, "All notifications marked as read.")


@admin_role_required
def manage_overview_view(request: HttpRequest) -> HttpResponse:
    """Render the Admin Operations Overview KPI & Reports dashboard."""
    return render(request, "dashboard/manage_overview.html", get_admin_overview_context())


class _CsvEcho:
    """Minimal buffer writing each CSV row directly to the HTTP stream."""

    def write(self, value: str) -> str:
        return value


def _stream_csv(headers: list[str], rows: Any, report_type: str):
    writer = csv.writer(_CsvEcho())
    try:
        yield writer.writerow(headers)
        for row in rows:
            yield writer.writerow(row)
    except (BrokenPipeError, ConnectionResetError):
        return
    except Exception:
        logging.getLogger("obs.security").warning("CSV export stream aborted type=%s", report_type)
        raise


@admin_role_required(permission="dashboard.export_reports")
@require_safe
@rate_limit("manage_report_export", limit=10, window_seconds=60, methods=("GET", "HEAD"))
def manage_report_export_view(request: HttpRequest) -> HttpResponse:
    """Stream an Orders, Inventory, or Sales summary report as a downloadable CSV."""
    report_type = request.GET.get("type", "orders")
    try:
        filename, headers, rows = build_csv_report(report_type)
    except ValidationError as exc:
        return HttpResponse(get_validation_error_message(exc), status=400, content_type="text/plain")
    response = StreamingHttpResponse(_stream_csv(headers, rows, report_type.strip().lower()[:16]), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


@admin_role_required
def manage_books_view(request: HttpRequest) -> HttpResponse:
    """Render searchable, filterable catalogue & inventory management table."""
    context = get_admin_books_context(
        query=request.GET.get("q", ""),
        genre_slug=request.GET.get("genre", ""),
        stock_filter=request.GET.get("stock", "all"),
        page_number=request.GET.get("page", 1),
    )
    return render(request, "dashboard/manage_books.html", context)


@admin_role_required(permission="dashboard.manage_catalogue")
@permission_required("dashboard.manage_stock", raise_exception=True)
@single_submission
def manage_book_create_view(request: HttpRequest) -> HttpResponse:
    """Create a new book in the catalogue with SSOT validators."""
    form = AdminBookForm(request.POST or None, request.FILES or None)
    if request.method == "POST":
        return _save_book_post(request, form, None)
    return render(request, "dashboard/manage_book_form.html", {"form": form, "book": None, "active_manage_tab": "books"})


@admin_role_required(permission="dashboard.manage_catalogue")
@single_submission
def manage_book_edit_view(request: HttpRequest, book_id: int) -> HttpResponse:
    """Edit an existing catalogue book record."""
    book = get_admin_book(book_id)
    form = AdminBookForm(request.POST or None, request.FILES or None, instance=book)
    if request.method == "POST":
        return _save_book_post(request, form, book)
    return render(request, "dashboard/manage_book_form.html", {"form": form, "book": book, "active_manage_tab": "books"})


@admin_role_required(permission="dashboard.manage_stock")
@require_POST
@single_submission
def manage_book_stock_view(request: HttpRequest, book_id: int) -> HttpResponse:
    """Adjust inventory stock inline via AJAX partial swap or PRG."""
    try:
        updated = adjust_book_stock(book_id, new_stock=request.POST.get("stock"), delta=request.POST.get("delta"),
                                    expected_stock=request.POST.get("expected_stock", ""), actor=request.user)
        return _stock_swap_response(request, updated, f'Updated stock for "{updated.title}" to {updated.stock}.')
    except Book.DoesNotExist:
        return HttpResponse("Book not found.", status=404)
    except ValidationError as exc:
        return _stock_swap_response(request, get_admin_book(book_id), get_validation_error_message(exc), variant="danger", status=422)


@admin_role_required(permission="dashboard.manage_catalogue")
@require_POST
@single_submission
def manage_book_delete_view(request: HttpRequest, book_id: int) -> HttpResponse:
    """Delete an unpurchased book with confirmation and idempotency token."""
    try:
        title = delete_book_from_admin(book_id, actor=request.user)
        messages.success(request, f'Removed "{title}" from the catalogue.')
    except Book.DoesNotExist:
        messages.error(request, "Book not found.")
    except ValidationError as exc:
        messages.error(request, get_validation_error_message(exc))
    return redirect("dashboard:manage_books")


@admin_role_required(permission="dashboard.manage_orders")
def manage_orders_view(request: HttpRequest) -> HttpResponse:
    """Render filterable Admin Order Operations portal."""
    context = get_admin_orders_context(
        status_filter=request.GET.get("status", "ALL"),
        query=request.GET.get("q", ""),
        page_number=request.GET.get("page", 1),
    )
    return render(request, "dashboard/manage_orders.html", context)


@admin_role_required(permission="dashboard.manage_orders")
@require_POST
@single_submission
def manage_order_status_view(request: HttpRequest, order_id: int) -> HttpResponse:
    """Update an order's operational status in-place via AJAX partial swap."""
    try:
        order = update_order_status(order_id, request.POST.get("status", ""), actor=request.user)
        return _order_row_response(request, order.pk, f"Order #{order.pk} updated to {order.get_status_display()}.")
    except Order.DoesNotExist:
        return HttpResponse("Order not found.", status=404)
    except ValidationError as exc:
        return _order_row_response(request, order_id, get_validation_error_message(exc), variant="danger", status=422)


@admin_role_required(permission="dashboard.manage_accounts")
def manage_users_view(request: HttpRequest) -> HttpResponse:
    """Render User & Role Management list with order and reading summaries."""
    context = get_admin_users_context(
        query=request.GET.get("q", ""),
        role_filter=request.GET.get("role", "ALL"),
        page_number=request.GET.get("page", 1),
    )
    return render(request, "dashboard/manage_users.html", context)


@admin_role_required(permission="dashboard.manage_accounts")
@require_POST
@single_submission
def manage_user_role_view(request: HttpRequest, user_id: int) -> HttpResponse:
    """Toggle a user's CUSTOMER / ADMIN role while blocking self-demotion."""
    try:
        updated = toggle_user_role(request.user, user_id, new_role=request.POST.get("role"))
        return _user_row_response(request, updated.pk, f"{updated.display_name} is now {updated.get_role_display()}.")
    except User.DoesNotExist:
        return HttpResponse("User not found.", status=404)
    except ValidationError as exc:
        return _user_row_response(request, user_id, get_validation_error_message(exc), variant="danger", status=422)


@admin_role_required(permission="dashboard.manage_accounts")
@single_submission
def manage_user_edit_view(request: HttpRequest, user_id: int) -> HttpResponse:
    """Edit a user account inline via AJAX partial swap or standalone form page."""
    managed_user = get_admin_user_row(user_id)
    if managed_user.protected_from(request.user):
        return render(request, "dashboard/forbidden.html", status=403)
    if request.method == "GET" and request.GET.get("cancel") == "1" and is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_user_row.html", {"managed_user": managed_user})
    form = AdminUserEditForm(request.POST or None, instance=managed_user, auto_id=f"id_managed_user_{managed_user.pk}_%s")
    if request.method == "POST":
        return _user_edit_post(request, managed_user, form)
    template = "dashboard/_manage_user_edit_row.html" if is_ajax_request(request) else "dashboard/manage_user_edit.html"
    renderer = render_partial_response if is_ajax_request(request) else render
    return renderer(request, template, {"managed_user": managed_user, "form": form, "active_manage_tab": "users"})


@admin_role_required(permission="dashboard.manage_accounts")
@require_POST
@single_submission
def manage_user_delete_view(request: HttpRequest, user_id: int) -> HttpResponse:
    """Delete a user account safely with idempotency, self-delete, and order checks."""
    try:
        msg = delete_user_from_admin(request.user, user_id)
    except User.DoesNotExist:
        return HttpResponse("User not found.", status=404)
    except ValidationError as exc:
        return _user_row_response(request, user_id, get_validation_error_message(exc), variant="danger", status=422)
    if is_ajax_request(request):
        res = HttpResponse("", headers={"X-Partial": "delete"})
        res["X-Toast-Message"] = msg
        res["X-Toast-Variant"] = "success"
        return res
    messages.success(request, msg)
    return redirect("dashboard:manage_users")


def _genre_row_response(request: HttpRequest, genre_id: int, toast: str, *, variant: str = "success", status: int = 200) -> HttpResponse:
    """Return swapped genre row partial for AJAX or PRG redirect."""
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_genre_row.html", {"genre": get_admin_genre_row(genre_id)}, toast=toast, variant=variant, status=status)
    if toast:
        (messages.error if variant == "danger" else messages.info if variant == "info" else messages.success)(request, toast)
    return redirect("dashboard:manage_genres")


def _genre_create_post(request: HttpRequest, form: AdminGenreForm) -> HttpResponse:
    """Handle Admin genre creation POST with idempotency and PRG redirect."""
    if form.is_valid():
        genre = save_genre_from_admin(form.cleaned_data, actor=request.user)
        messages.success(request, f'Added genre "{genre.name}".')
        return redirect("dashboard:manage_genres")
    messages.error(request, "Please correct the highlighted genre details.")
    return render(request, "dashboard/manage_genres.html", {**get_admin_genres_context(), "form": form})


def _genre_edit_post(request: HttpRequest, genre: Genre, form: AdminGenreForm) -> HttpResponse:
    """Validate and save genre edit form with idempotency and AJAX partial support."""
    if form.is_valid():
        updated = save_genre_from_admin(form.cleaned_data, genre_id=genre.pk, actor=request.user)
        return _genre_row_response(request, updated.pk, f'Updated genre "{updated.name}".')
    toast = "Please correct the highlighted genre details."
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_genre_edit_row.html", {"genre": genre, "form": form}, toast=toast, variant="danger", status=422)
    messages.error(request, toast)
    return render(request, "dashboard/manage_genre_edit.html", {"genre": genre, "form": form, "active_manage_tab": "genres"})


@admin_role_required(permission="dashboard.manage_catalogue")
@single_submission
def manage_genres_view(request: HttpRequest) -> HttpResponse:
    """List genres with book counts and create new genres in Admin Taxonomy."""
    form = AdminGenreForm(request.POST or None)
    if request.method == "POST":
        return _genre_create_post(request, form)
    ctx = get_admin_genres_context(query=request.GET.get("q", ""), page_number=request.GET.get("page", 1))
    return render(request, "dashboard/manage_genres.html", {**ctx, "form": AdminGenreForm()})


@admin_role_required(permission="dashboard.manage_catalogue")
@single_submission
def manage_genre_edit_view(request: HttpRequest, genre_id: int) -> HttpResponse:
    """Edit a genre inline via AJAX row swap or standalone edit page."""
    genre = get_admin_genre_row(genre_id)
    if request.method == "GET" and request.GET.get("cancel") == "1" and is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_genre_row.html", {"genre": genre})
    form = AdminGenreForm(request.POST or None, instance=genre, auto_id=f"id_genre_{genre.pk}_%s")
    if request.method == "POST":
        return _genre_edit_post(request, genre, form)
    template = "dashboard/_manage_genre_edit_row.html" if is_ajax_request(request) else "dashboard/manage_genre_edit.html"
    renderer = render_partial_response if is_ajax_request(request) else render
    return renderer(request, template, {"genre": genre, "form": form, "active_manage_tab": "genres"})


@admin_role_required(permission="dashboard.manage_catalogue")
@require_POST
@single_submission
def manage_genre_delete_view(request: HttpRequest, genre_id: int) -> HttpResponse:
    """Delete an unused genre with idempotency and book-assignment protection."""
    try:
        name = delete_genre_from_admin(genre_id, actor=request.user)
    except Genre.DoesNotExist:
        return HttpResponse("Genre not found.", status=404)
    except ValidationError as exc:
        return _genre_row_response(request, genre_id, get_validation_error_message(exc), variant="danger", status=422)
    msg = f'Deleted genre "{name}".'
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_empty_row.html", {}, toast=msg, variant="success")
    messages.success(request, msg)
    return redirect("dashboard:manage_genres")


def _author_row_response(request: HttpRequest, author_id: int, toast: str, *, variant: str = "success", status: int = 200) -> HttpResponse:
    """Return swapped author row partial for AJAX or PRG redirect."""
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_author_row.html", {"author": get_admin_author_row(author_id)}, toast=toast, variant=variant, status=status)
    if toast:
        (messages.error if variant == "danger" else messages.info if variant == "info" else messages.success)(request, toast)
    return redirect("dashboard:manage_authors")


def _author_create_post(request: HttpRequest, form: AdminAuthorForm) -> HttpResponse:
    """Handle Admin author creation POST with idempotency and PRG redirect."""
    if form.is_valid():
        author = save_author_from_admin(form.cleaned_data, actor=request.user)
        messages.success(request, f'Added author "{author.name}".')
        return redirect("dashboard:manage_authors")
    messages.error(request, "Please correct the highlighted author details.")
    return render(request, "dashboard/manage_authors.html", {**get_admin_authors_context(), "form": form})


def _author_edit_post(request: HttpRequest, author: Author, form: AdminAuthorForm) -> HttpResponse:
    """Validate and save author edit form with idempotency and AJAX partial support."""
    if form.is_valid():
        updated = save_author_from_admin(form.cleaned_data, author_id=author.pk, actor=request.user)
        return _author_row_response(request, updated.pk, f'Updated author "{updated.name}".')
    toast = "Please correct the highlighted author details."
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_author_edit_row.html", {"author": author, "form": form}, toast=toast, variant="danger", status=422)
    messages.error(request, toast)
    return render(request, "dashboard/manage_author_edit.html", {"author": author, "form": form, "active_manage_tab": "authors"})


@admin_role_required(permission="dashboard.manage_catalogue")
@single_submission
def manage_authors_view(request: HttpRequest) -> HttpResponse:
    """List authors with book counts and create new authors in Admin Taxonomy."""
    form = AdminAuthorForm(request.POST or None)
    if request.method == "POST":
        return _author_create_post(request, form)
    ctx = get_admin_authors_context(query=request.GET.get("q", ""), page_number=request.GET.get("page", 1))
    return render(request, "dashboard/manage_authors.html", {**ctx, "form": AdminAuthorForm()})


@admin_role_required(permission="dashboard.manage_catalogue")
@single_submission
def manage_author_edit_view(request: HttpRequest, author_id: int) -> HttpResponse:
    """Edit an author inline via AJAX row swap or standalone edit page."""
    author = get_admin_author_row(author_id)
    if request.method == "GET" and request.GET.get("cancel") == "1" and is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_author_row.html", {"author": author})
    form = AdminAuthorForm(request.POST or None, instance=author, auto_id=f"id_author_{author.pk}_%s")
    if request.method == "POST":
        return _author_edit_post(request, author, form)
    template = "dashboard/_manage_author_edit_row.html" if is_ajax_request(request) else "dashboard/manage_author_edit.html"
    renderer = render_partial_response if is_ajax_request(request) else render
    return renderer(request, template, {"author": author, "form": form, "active_manage_tab": "authors"})


@admin_role_required(permission="dashboard.manage_catalogue")
@require_POST
@single_submission
def manage_author_delete_view(request: HttpRequest, author_id: int) -> HttpResponse:
    """Delete an unused author with idempotency and book-assignment protection."""
    try:
        name = delete_author_from_admin(author_id, actor=request.user)
    except Author.DoesNotExist:
        return HttpResponse("Author not found.", status=404)
    except ValidationError as exc:
        return _author_row_response(request, author_id, get_validation_error_message(exc), variant="danger", status=422)
    msg = f'Deleted author "{name}".'
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_empty_row.html", {}, toast=msg, variant="success")
    messages.success(request, msg)
    return redirect("dashboard:manage_authors")


def _promo_window_initial() -> dict[str, Any]:
    now = timezone.localtime().replace(second=0, microsecond=0)
    return {"valid_from": now, "valid_until": now + timedelta(days=30), "is_active": True}


def _promotions_render(request: HttpRequest, *, offer_form=None, coupon_form=None, promo_tab="offers") -> HttpResponse:
    ctx = get_admin_promotions_context(
        tab=promo_tab,
        offer_page=request.GET.get("offer_page", 1),
        coupon_page=request.GET.get("coupon_page", 1),
    )
    ctx["offer_form"] = offer_form or AdminOfferForm(prefix="offer", initial=_promo_window_initial())
    ctx["coupon_form"] = coupon_form or AdminCouponForm(prefix="coupon", initial={**_promo_window_initial(), "per_user_limit": 1, "min_order_amount": 0})
    return render(request, "dashboard/manage_promotions.html", ctx)


@admin_role_required(permission="dashboard.manage_promotions")
@require_safe
@rate_limit("promo_user_search", limit=60, window_seconds=60, methods=("GET",))
def manage_promo_user_search_view(request: HttpRequest) -> JsonResponse:
    """Return a small page of active users for promotion targeting pickers."""
    return JsonResponse(search_promo_target_users(request.GET.get("q", ""), request.GET.get("page", 1)))


@admin_role_required(permission="dashboard.manage_promotions")
def manage_promotions_view(request: HttpRequest) -> HttpResponse:
    """Render the Admin Promotions Console with active Offers and Coupons."""
    return _promotions_render(request, promo_tab=request.GET.get("tab", "offers"))


@admin_role_required(permission="dashboard.manage_promotions")
@require_POST
@single_submission
def manage_offer_create_view(request: HttpRequest) -> HttpResponse:
    """Create a storefront Offer from the Promotions Console."""
    form = AdminOfferForm(request.POST, prefix="offer")
    if form.is_valid():
        offer = save_offer_from_admin(form.cleaned_data, actor=request.user)
        messages.success(request, f'Created offer "{offer.title}".')
        return redirect("dashboard:manage_promotions")
    messages.error(request, "Please correct the highlighted offer fields.")
    return _promotions_render(request, offer_form=form, promo_tab="offers")


@admin_role_required(permission="dashboard.manage_promotions")
@single_submission
def manage_offer_edit_view(request: HttpRequest, offer_id: int) -> HttpResponse:
    """Edit an existing Offer and return to Promotions Console."""
    offer = get_admin_offer_row(offer_id)
    form = AdminOfferForm(request.POST or None, instance=offer, prefix=f"offer-{offer.pk}")
    if request.method == "POST":
        if form.is_valid():
            updated = save_offer_from_admin(form.cleaned_data, offer_id=offer.pk, actor=request.user)
            messages.success(request, f'Updated offer "{updated.title}".')
            return redirect("dashboard:manage_promotions")
        messages.error(request, "Please correct the highlighted offer fields.")
    return render(request, "dashboard/manage_offer_edit.html", {"offer": offer, "form": form, "active_manage_tab": "promotions"})


@admin_role_required(permission="dashboard.manage_promotions")
@require_POST
@single_submission
def manage_offer_toggle_view(request: HttpRequest, offer_id: int) -> HttpResponse:
    """Toggle an Offer active/paused state via AJAX or PRG."""
    try:
        offer = toggle_offer_active(offer_id, actor=request.user)
    except Offer.DoesNotExist:
        return HttpResponse("Offer not found.", status=404)
    toast = f'Offer "{offer.title}" is now {"Active" if offer.is_active else "Paused"}.'
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_offer_row.html", {"offer": offer}, toast=toast)
    messages.success(request, toast)
    return redirect("dashboard:manage_promotions")


@admin_role_required(permission="dashboard.manage_promotions")
@require_POST
@single_submission
def manage_offer_delete_view(request: HttpRequest, offer_id: int) -> HttpResponse:
    """Delete an Offer with idempotency protection."""
    try:
        title = delete_offer_from_admin(offer_id, actor=request.user)
    except Offer.DoesNotExist:
        return HttpResponse("Offer not found.", status=404)
    msg = f'Deleted offer "{title}".'
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_empty_row.html", {}, toast=msg, variant="success")
    messages.success(request, msg)
    return redirect("dashboard:manage_promotions")


@admin_role_required(permission="dashboard.manage_promotions")
@require_POST
@single_submission
def manage_coupon_create_view(request: HttpRequest) -> HttpResponse:
    """Create a Public, Unlisted, or Targeted Coupon."""
    form = AdminCouponForm(request.POST, prefix="coupon")
    if form.is_valid():
        coupon = save_coupon_from_admin(form.cleaned_data, actor=request.user)
        messages.success(request, f'Created coupon "{coupon.code}".')
        return redirect("dashboard:manage_promotions")
    messages.error(request, "Please correct the highlighted coupon fields.")
    return _promotions_render(request, coupon_form=form, promo_tab="coupons")


@admin_role_required(permission="dashboard.manage_promotions")
@single_submission
def manage_coupon_edit_view(request: HttpRequest, coupon_id: int) -> HttpResponse:
    """Edit an existing Coupon and return to Promotions Console."""
    coupon = get_admin_coupon_row(coupon_id)
    form = AdminCouponForm(request.POST or None, instance=coupon, prefix=f"coupon-{coupon.pk}")
    if request.method == "POST":
        if form.is_valid():
            try:
                updated = save_coupon_from_admin(form.cleaned_data, coupon_id=coupon.pk, actor=request.user)
            except ValidationError as exc:
                form.add_error("usage_limit", exc)
            else:
                messages.success(request, f'Updated coupon "{updated.code}".')
                return redirect("dashboard:manage_promotions")
        messages.error(request, "Please correct the highlighted coupon fields.")
    return render(request, "dashboard/manage_coupon_edit.html", {"coupon": coupon, "form": form, "active_manage_tab": "promotions"})


@admin_role_required(permission="dashboard.manage_promotions")
@require_POST
@single_submission
def manage_coupon_toggle_view(request: HttpRequest, coupon_id: int) -> HttpResponse:
    """Toggle a Coupon active/paused state via AJAX or PRG."""
    try:
        coupon = toggle_coupon_active(coupon_id, actor=request.user)
    except Coupon.DoesNotExist:
        return HttpResponse("Coupon not found.", status=404)
    toast = f'Coupon "{coupon.code}" is now {"Active" if coupon.is_active else "Paused"}.'
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_coupon_row.html", {"coupon": coupon}, toast=toast)
    messages.success(request, toast)
    return redirect("dashboard:manage_promotions")


@admin_role_required(permission="dashboard.manage_promotions")
@require_POST
@single_submission
def manage_coupon_delete_view(request: HttpRequest, coupon_id: int) -> HttpResponse:
    """Delete a Coupon with idempotency protection."""
    try:
        code = delete_coupon_from_admin(coupon_id, actor=request.user)
    except Coupon.DoesNotExist:
        return HttpResponse("Coupon not found.", status=404)
    msg = f'Deleted coupon "{code}".'
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_empty_row.html", {}, toast=msg, variant="success")
    messages.success(request, msg)
    return redirect("dashboard:manage_promotions")


@login_required
def notification_history_view(request):
    page = notification_history(request.user, request.GET.get("page"))
    return render(request, "dashboard/notifications.html", {"page_obj": page})
