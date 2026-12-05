"""URL routes for My Library dashboard, reading list status, and wishlist endpoints."""

from django.urls import path

from .views import (
    my_library_view,
    set_reading_status_view,
    toggle_wishlist_view,
    update_goal_view,
)

app_name = "reading"

urlpatterns = [
    path("library/", my_library_view, name="my_library"),
    path("library/goal/", update_goal_view, name="update_goal"),
    path("reading/wishlist/toggle/<int:book_id>/", toggle_wishlist_view, name="toggle_wishlist"),
    path("reading/status/<int:book_id>/", set_reading_status_view, name="set_reading_status"),
]
