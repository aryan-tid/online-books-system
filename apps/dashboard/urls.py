"""URL routes for notifications, styleguide, and custom Admin Operations Portal."""

from django.urls import path

from .views import (
    manage_author_delete_view,
    manage_author_edit_view,
    manage_authors_view,
    manage_book_create_view,
    manage_book_delete_view,
    manage_book_edit_view,
    manage_book_stock_view,
    manage_books_view,
    manage_genre_delete_view,
    manage_genre_edit_view,
    manage_genres_view,
    manage_order_status_view,
    manage_orders_view,
    manage_overview_view,
    manage_report_export_view,
    manage_user_delete_view,
    manage_user_edit_view,
    manage_user_role_view,
    manage_users_view,
    mark_notifications_read_view,
    styleguide_home,
)

app_name = "dashboard"

urlpatterns = [
    path("styleguide/", styleguide_home, name="styleguide"),
    path("dashboard/notifications/mark-read/", mark_notifications_read_view, name="notifications_mark_read"),
    path("manage/", manage_overview_view, name="manage_overview"),
    path("manage/reports/export/", manage_report_export_view, name="manage_report_export"),
    path("manage/books/", manage_books_view, name="manage_books"),
    path("manage/books/new/", manage_book_create_view, name="manage_book_create"),
    path("manage/books/<int:book_id>/edit/", manage_book_edit_view, name="manage_book_edit"),
    path("manage/books/<int:book_id>/stock/", manage_book_stock_view, name="manage_book_stock"),
    path("manage/books/<int:book_id>/delete/", manage_book_delete_view, name="manage_book_delete"),
    path("manage/genres/", manage_genres_view, name="manage_genres"),
    path("manage/genres/<int:genre_id>/edit/", manage_genre_edit_view, name="manage_genre_edit"),
    path("manage/genres/<int:genre_id>/delete/", manage_genre_delete_view, name="manage_genre_delete"),
    path("manage/authors/", manage_authors_view, name="manage_authors"),
    path("manage/authors/<int:author_id>/edit/", manage_author_edit_view, name="manage_author_edit"),
    path("manage/authors/<int:author_id>/delete/", manage_author_delete_view, name="manage_author_delete"),
    path("manage/orders/", manage_orders_view, name="manage_orders"),
    path("manage/orders/<int:order_id>/status/", manage_order_status_view, name="manage_order_status"),
    path("manage/users/", manage_users_view, name="manage_users"),
    path("manage/users/<int:user_id>/edit/", manage_user_edit_view, name="manage_user_edit"),
    path("manage/users/<int:user_id>/delete/", manage_user_delete_view, name="manage_user_delete"),
    path("manage/users/<int:user_id>/role/", manage_user_role_view, name="manage_user_role"),
]
