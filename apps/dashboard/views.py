"""Thin HTTP controllers (<25 lines each) for notifications and Admin Operations Portal."""

from __future__ import annotations

from datetime import timedelta
import csv
from typing import Any

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.catalogue.models import Author, Book, Genre
from apps.core.http import get_validation_error_message, is_ajax_request, render_partial_response
from apps.core.idempotency import consume_submission_token, is_submission_token_valid
from apps.orders.models import Coupon, Offer, Order

from .context_processors import notification_bell
from .decorators import admin_role_required
from .forms import AdminAuthorForm, AdminBookForm, AdminCouponForm, AdminGenreForm, AdminOfferForm, AdminUserEditForm
from .selectors import (
    build_csv_report,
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
    if not is_submission_token_valid(request):
        messages.info(request, "This request was already processed.")
        return redirect("dashboard:manage_books")
    if form.is_valid():
        consume_submission_token(request)
        saved = save_book_from_admin(form.cleaned_data, book_id=book.pk if book else None)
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
    if not is_submission_token_valid(request):
        return _user_row_response(request, managed_user.pk, "This request was already processed.", variant="info")
    if form.is_valid():
        try:
            consume_submission_token(request)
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
def mark_notifications_read_view(request: HttpRequest) -> HttpResponse:
    """Mark one or all unread notifications for the authenticated user as read."""
    if not consume_submission_token(request):
        return _bell_response(request, "Notifications already updated.", variant="info")
    notif_id = request.POST.get("notification_id", "").strip()
    if notif_id.isdigit():
        mark_notification_read(request.user, int(notif_id))
        return _bell_response(request, "Notification marked as read.")
    mark_all_notifications_read(request.user)
    return _bell_response(request, "All notifications marked as read.")


@admin_role_required
def manage_overview_view(request: HttpRequest) -> HttpResponse:
    """Render the Admin Operations Overview KPI & Reports dashboard."""
    return render(request, "dashboard/manage_overview.html", get_admin_overview_context())


@admin_role_required
def manage_report_export_view(request: HttpRequest) -> HttpResponse:
    """Stream an Orders, Inventory, or Sales summary report as a downloadable CSV."""
    try:
        filename, headers, rows = build_csv_report(request.GET.get("type", "orders"))
    except ValidationError as exc:
        return HttpResponse(get_validation_error_message(exc), status=400, content_type="text/plain")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow(headers)
    writer.writerows(rows)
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


@admin_role_required
def manage_book_create_view(request: HttpRequest) -> HttpResponse:
    """Create a new book in the catalogue with SSOT validators."""
    form = AdminBookForm(request.POST or None, request.FILES or None)
    if request.method == "POST":
        return _save_book_post(request, form, None)
    return render(request, "dashboard/manage_book_form.html", {"form": form, "book": None, "active_manage_tab": "books"})


@admin_role_required
def manage_book_edit_view(request: HttpRequest, book_id: int) -> HttpResponse:
    """Edit an existing catalogue book record."""
    book = get_object_or_404(Book.objects.select_related("author", "genre"), pk=book_id)
    form = AdminBookForm(request.POST or None, request.FILES or None, instance=book)
    if request.method == "POST":
        return _save_book_post(request, form, book)
    return render(request, "dashboard/manage_book_form.html", {"form": form, "book": book, "active_manage_tab": "books"})


@admin_role_required
@require_POST
def manage_book_stock_view(request: HttpRequest, book_id: int) -> HttpResponse:
    """Adjust inventory stock inline via AJAX partial swap or PRG."""
    book = get_object_or_404(Book.objects.select_related("author", "genre"), pk=book_id)
    if not consume_submission_token(request):
        return _stock_swap_response(request, book, "This request was already processed.", variant="info")
    try:
        updated = adjust_book_stock(book_id, new_stock=request.POST.get("stock"), delta=request.POST.get("delta"))
        return _stock_swap_response(request, updated, f'Updated stock for "{updated.title}" to {updated.stock}.')
    except ValidationError as exc:
        return _stock_swap_response(request, book, get_validation_error_message(exc), variant="danger", status=422)


@admin_role_required
@require_POST
def manage_book_delete_view(request: HttpRequest, book_id: int) -> HttpResponse:
    """Delete an unpurchased book with confirmation and idempotency token."""
    if not consume_submission_token(request):
        messages.info(request, "This request was already processed.")
        return redirect("dashboard:manage_books")
    try:
        title = delete_book_from_admin(book_id)
        messages.success(request, f'Removed "{title}" from the catalogue.')
    except Book.DoesNotExist:
        messages.error(request, "Book not found.")
    except ValidationError as exc:
        messages.error(request, get_validation_error_message(exc))
    return redirect("dashboard:manage_books")


@admin_role_required
def manage_orders_view(request: HttpRequest) -> HttpResponse:
    """Render filterable Admin Order Operations portal."""
    context = get_admin_orders_context(
        status_filter=request.GET.get("status", "ALL"),
        query=request.GET.get("q", ""),
        page_number=request.GET.get("page", 1),
    )
    return render(request, "dashboard/manage_orders.html", context)


@admin_role_required
@require_POST
def manage_order_status_view(request: HttpRequest, order_id: int) -> HttpResponse:
    """Update an order's operational status in-place via AJAX partial swap."""
    if not consume_submission_token(request):
        return _order_row_response(request, order_id, "This request was already processed.", variant="info")
    try:
        order = update_order_status(order_id, request.POST.get("status", ""))
        return _order_row_response(request, order.pk, f"Order #{order.pk} updated to {order.get_status_display()}.")
    except Order.DoesNotExist:
        return HttpResponse("Order not found.", status=404)
    except ValidationError as exc:
        return _order_row_response(request, order_id, get_validation_error_message(exc), variant="danger", status=422)


@admin_role_required
def manage_users_view(request: HttpRequest) -> HttpResponse:
    """Render User & Role Management list with order and reading summaries."""
    context = get_admin_users_context(
        query=request.GET.get("q", ""),
        role_filter=request.GET.get("role", "ALL"),
        page_number=request.GET.get("page", 1),
    )
    return render(request, "dashboard/manage_users.html", context)


@admin_role_required
@require_POST
def manage_user_role_view(request: HttpRequest, user_id: int) -> HttpResponse:
    """Toggle a user's CUSTOMER / ADMIN role while blocking self-demotion."""
    if not consume_submission_token(request):
        return _user_row_response(request, user_id, "This request was already processed.", variant="info")
    try:
        updated = toggle_user_role(request.user, user_id, new_role=request.POST.get("role"))
        return _user_row_response(request, updated.pk, f"{updated.display_name} is now {updated.get_role_display()}.")
    except User.DoesNotExist:
        return HttpResponse("User not found.", status=404)
    except ValidationError as exc:
        return _user_row_response(request, user_id, get_validation_error_message(exc), variant="danger", status=422)


@admin_role_required
def manage_user_edit_view(request: HttpRequest, user_id: int) -> HttpResponse:
    """Edit a user account inline via AJAX partial swap or standalone form page."""
    managed_user = get_admin_user_row(user_id)
    if request.method == "GET" and request.GET.get("cancel") == "1" and is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_user_row.html", {"managed_user": managed_user})
    form = AdminUserEditForm(request.POST or None, instance=managed_user)
    if request.method == "POST":
        return _user_edit_post(request, managed_user, form)
    template = "dashboard/_manage_user_edit_row.html" if is_ajax_request(request) else "dashboard/manage_user_edit.html"
    return render(request, template, {"managed_user": managed_user, "form": form, "active_manage_tab": "users"})


@admin_role_required
@require_POST
def manage_user_delete_view(request: HttpRequest, user_id: int) -> HttpResponse:
    """Delete a user account safely with idempotency, self-delete, and order checks."""
    if not consume_submission_token(request):
        return _user_row_response(request, user_id, "This request was already processed.", variant="info")
    try:
        msg = delete_user_from_admin(request.user, user_id)
    except User.DoesNotExist:
        return HttpResponse("User not found.", status=404)
    except ValidationError as exc:
        return _user_row_response(request, user_id, get_validation_error_message(exc), variant="danger", status=422)
    if is_ajax_request(request):
        res = HttpResponse("")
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
    if not is_submission_token_valid(request):
        messages.info(request, "This request was already processed.")
        return redirect("dashboard:manage_genres")
    if form.is_valid():
        consume_submission_token(request)
        genre = save_genre_from_admin(form.cleaned_data)
        messages.success(request, f'Added genre "{genre.name}".')
        return redirect("dashboard:manage_genres")
    messages.error(request, "Please correct the highlighted genre details.")
    return render(request, "dashboard/manage_genres.html", {**get_admin_genres_context(), "form": form})


def _genre_edit_post(request: HttpRequest, genre: Genre, form: AdminGenreForm) -> HttpResponse:
    """Validate and save genre edit form with idempotency and AJAX partial support."""
    if not is_submission_token_valid(request):
        return _genre_row_response(request, genre.pk, "This request was already processed.", variant="info")
    if form.is_valid():
        consume_submission_token(request)
        updated = save_genre_from_admin(form.cleaned_data, genre_id=genre.pk)
        return _genre_row_response(request, updated.pk, f'Updated genre "{updated.name}".')
    toast = "Please correct the highlighted genre details."
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_genre_edit_row.html", {"genre": genre, "form": form}, toast=toast, variant="danger", status=422)
    messages.error(request, toast)
    return render(request, "dashboard/manage_genre_edit.html", {"genre": genre, "form": form, "active_manage_tab": "genres"})


@admin_role_required
def manage_genres_view(request: HttpRequest) -> HttpResponse:
    """List genres with book counts and create new genres in Admin Taxonomy."""
    form = AdminGenreForm(request.POST or None)
    if request.method == "POST":
        return _genre_create_post(request, form)
    ctx = get_admin_genres_context(query=request.GET.get("q", ""), page_number=request.GET.get("page", 1))
    return render(request, "dashboard/manage_genres.html", {**ctx, "form": AdminGenreForm()})


@admin_role_required
def manage_genre_edit_view(request: HttpRequest, genre_id: int) -> HttpResponse:
    """Edit a genre inline via AJAX row swap or standalone edit page."""
    genre = get_admin_genre_row(genre_id)
    if request.method == "GET" and request.GET.get("cancel") == "1" and is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_genre_row.html", {"genre": genre})
    form = AdminGenreForm(request.POST or None, instance=genre)
    if request.method == "POST":
        return _genre_edit_post(request, genre, form)
    template = "dashboard/_manage_genre_edit_row.html" if is_ajax_request(request) else "dashboard/manage_genre_edit.html"
    return render(request, template, {"genre": genre, "form": form, "active_manage_tab": "genres"})


@admin_role_required
@require_POST
def manage_genre_delete_view(request: HttpRequest, genre_id: int) -> HttpResponse:
    """Delete an unused genre with idempotency and book-assignment protection."""
    if not consume_submission_token(request):
        return _genre_row_response(request, genre_id, "This request was already processed.", variant="info")
    try:
        name = delete_genre_from_admin(genre_id)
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
    if not is_submission_token_valid(request):
        messages.info(request, "This request was already processed.")
        return redirect("dashboard:manage_authors")
    if form.is_valid():
        consume_submission_token(request)
        author = save_author_from_admin(form.cleaned_data)
        messages.success(request, f'Added author "{author.name}".')
        return redirect("dashboard:manage_authors")
    messages.error(request, "Please correct the highlighted author details.")
    return render(request, "dashboard/manage_authors.html", {**get_admin_authors_context(), "form": form})


def _author_edit_post(request: HttpRequest, author: Author, form: AdminAuthorForm) -> HttpResponse:
    """Validate and save author edit form with idempotency and AJAX partial support."""
    if not is_submission_token_valid(request):
        return _author_row_response(request, author.pk, "This request was already processed.", variant="info")
    if form.is_valid():
        consume_submission_token(request)
        updated = save_author_from_admin(form.cleaned_data, author_id=author.pk)
        return _author_row_response(request, updated.pk, f'Updated author "{updated.name}".')
    toast = "Please correct the highlighted author details."
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_author_edit_row.html", {"author": author, "form": form}, toast=toast, variant="danger", status=422)
    messages.error(request, toast)
    return render(request, "dashboard/manage_author_edit.html", {"author": author, "form": form, "active_manage_tab": "authors"})


@admin_role_required
def manage_authors_view(request: HttpRequest) -> HttpResponse:
    """List authors with book counts and create new authors in Admin Taxonomy."""
    form = AdminAuthorForm(request.POST or None)
    if request.method == "POST":
        return _author_create_post(request, form)
    ctx = get_admin_authors_context(query=request.GET.get("q", ""), page_number=request.GET.get("page", 1))
    return render(request, "dashboard/manage_authors.html", {**ctx, "form": AdminAuthorForm()})


@admin_role_required
def manage_author_edit_view(request: HttpRequest, author_id: int) -> HttpResponse:
    """Edit an author inline via AJAX row swap or standalone edit page."""
    author = get_admin_author_row(author_id)
    if request.method == "GET" and request.GET.get("cancel") == "1" and is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_author_row.html", {"author": author})
    form = AdminAuthorForm(request.POST or None, instance=author)
    if request.method == "POST":
        return _author_edit_post(request, author, form)
    template = "dashboard/_manage_author_edit_row.html" if is_ajax_request(request) else "dashboard/manage_author_edit.html"
    return render(request, template, {"author": author, "form": form, "active_manage_tab": "authors"})


@admin_role_required
@require_POST
def manage_author_delete_view(request: HttpRequest, author_id: int) -> HttpResponse:
    """Delete an unused author with idempotency and book-assignment protection."""
    if not consume_submission_token(request):
        return _author_row_response(request, author_id, "This request was already processed.", variant="info")
    try:
        name = delete_author_from_admin(author_id)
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
    ctx = get_admin_promotions_context(tab=promo_tab)
    ctx["offer_form"] = offer_form or AdminOfferForm(initial=_promo_window_initial())
    ctx["coupon_form"] = coupon_form or AdminCouponForm(initial={**_promo_window_initial(), "per_user_limit": 1, "min_order_amount": 0})
    return render(request, "dashboard/manage_promotions.html", ctx)


@admin_role_required
def manage_promotions_view(request: HttpRequest) -> HttpResponse:
    """Render the Admin Promotions Console with active Offers and Coupons."""
    return _promotions_render(request, promo_tab=request.GET.get("tab", "offers"))


@admin_role_required
@require_POST
def manage_offer_create_view(request: HttpRequest) -> HttpResponse:
    """Create a storefront Offer from the Promotions Console."""
    if not is_submission_token_valid(request):
        messages.info(request, "This request was already processed.")
        return redirect("dashboard:manage_promotions")
    form = AdminOfferForm(request.POST)
    if form.is_valid():
        consume_submission_token(request)
        offer = save_offer_from_admin(form.cleaned_data)
        messages.success(request, f'Created offer "{offer.title}".')
        return redirect("dashboard:manage_promotions")
    messages.error(request, "Please correct the highlighted offer fields.")
    return _promotions_render(request, offer_form=form, promo_tab="offers")


@admin_role_required
def manage_offer_edit_view(request: HttpRequest, offer_id: int) -> HttpResponse:
    """Edit an existing Offer and return to Promotions Console."""
    offer = get_admin_offer_row(offer_id)
    form = AdminOfferForm(request.POST or None, instance=offer)
    if request.method == "POST":
        if not is_submission_token_valid(request):
            messages.info(request, "This request was already processed.")
            return redirect("dashboard:manage_promotions")
        if form.is_valid():
            consume_submission_token(request)
            updated = save_offer_from_admin(form.cleaned_data, offer_id=offer.pk)
            messages.success(request, f'Updated offer "{updated.title}".')
            return redirect("dashboard:manage_promotions")
        messages.error(request, "Please correct the highlighted offer fields.")
    return render(request, "dashboard/manage_offer_edit.html", {"offer": offer, "form": form, "active_manage_tab": "promotions"})


@admin_role_required
@require_POST
def manage_offer_toggle_view(request: HttpRequest, offer_id: int) -> HttpResponse:
    """Toggle an Offer active/paused state via AJAX or PRG."""
    if not consume_submission_token(request):
        toast, variant = "This request was already processed.", "info"
        offer = get_admin_offer_row(offer_id)
    else:
        offer = toggle_offer_active(offer_id)
        toast, variant = f'Offer "{offer.title}" is now {"Active" if offer.is_active else "Paused"}.', "success"
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_offer_row.html", {"offer": offer}, toast=toast, variant=variant)
    messages.success(request, toast)
    return redirect("dashboard:manage_promotions")


@admin_role_required
@require_POST
def manage_offer_delete_view(request: HttpRequest, offer_id: int) -> HttpResponse:
    """Delete an Offer with idempotency protection."""
    if not consume_submission_token(request):
        return redirect("dashboard:manage_promotions")
    try:
        title = delete_offer_from_admin(offer_id)
    except Offer.DoesNotExist:
        return HttpResponse("Offer not found.", status=404)
    msg = f'Deleted offer "{title}".'
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_empty_row.html", {}, toast=msg, variant="success")
    messages.success(request, msg)
    return redirect("dashboard:manage_promotions")


@admin_role_required
@require_POST
def manage_coupon_create_view(request: HttpRequest) -> HttpResponse:
    """Create a Public, Unlisted, or Targeted Coupon."""
    if not is_submission_token_valid(request):
        messages.info(request, "This request was already processed.")
        return redirect("dashboard:manage_promotions")
    form = AdminCouponForm(request.POST)
    if form.is_valid():
        consume_submission_token(request)
        coupon = save_coupon_from_admin(form.cleaned_data)
        messages.success(request, f'Created coupon "{coupon.code}".')
        return redirect("dashboard:manage_promotions")
    messages.error(request, "Please correct the highlighted coupon fields.")
    return _promotions_render(request, coupon_form=form, promo_tab="coupons")


@admin_role_required
def manage_coupon_edit_view(request: HttpRequest, coupon_id: int) -> HttpResponse:
    """Edit an existing Coupon and return to Promotions Console."""
    coupon = get_admin_coupon_row(coupon_id)
    form = AdminCouponForm(request.POST or None, instance=coupon)
    if request.method == "POST":
        if not is_submission_token_valid(request):
            messages.info(request, "This request was already processed.")
            return redirect("dashboard:manage_promotions")
        if form.is_valid():
            consume_submission_token(request)
            updated = save_coupon_from_admin(form.cleaned_data, coupon_id=coupon.pk)
            messages.success(request, f'Updated coupon "{updated.code}".')
            return redirect("dashboard:manage_promotions")
        messages.error(request, "Please correct the highlighted coupon fields.")
    return render(request, "dashboard/manage_coupon_edit.html", {"coupon": coupon, "form": form, "active_manage_tab": "promotions"})


@admin_role_required
@require_POST
def manage_coupon_toggle_view(request: HttpRequest, coupon_id: int) -> HttpResponse:
    """Toggle a Coupon active/paused state via AJAX or PRG."""
    if not consume_submission_token(request):
        toast, variant = "This request was already processed.", "info"
        coupon = get_admin_coupon_row(coupon_id)
    else:
        coupon = toggle_coupon_active(coupon_id)
        toast, variant = f'Coupon "{coupon.code}" is now {"Active" if coupon.is_active else "Paused"}.', "success"
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_manage_coupon_row.html", {"coupon": coupon}, toast=toast, variant=variant)
    messages.success(request, toast)
    return redirect("dashboard:manage_promotions")


@admin_role_required
@require_POST
def manage_coupon_delete_view(request: HttpRequest, coupon_id: int) -> HttpResponse:
    """Delete a Coupon with idempotency protection."""
    if not consume_submission_token(request):
        return redirect("dashboard:manage_promotions")
    try:
        code = delete_coupon_from_admin(coupon_id)
    except Coupon.DoesNotExist:
        return HttpResponse("Coupon not found.", status=404)
    msg = f'Deleted coupon "{code}".'
    if is_ajax_request(request):
        return render_partial_response(request, "dashboard/_empty_row.html", {}, toast=msg, variant="success")
    messages.success(request, msg)
    return redirect("dashboard:manage_promotions")
