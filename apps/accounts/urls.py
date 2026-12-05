"""URL routes for customer registration, login, logout, and profile."""

from django.urls import path

from .views import (
    delete_address_view,
    login_view,
    logout_view,
    profile_view,
    register_view,
    save_address_view,
    set_default_address_view,
)

app_name = "accounts"

urlpatterns = [
    path("register/", register_view, name="register"),
    path("login/", login_view, name="login"),
    path("logout/", logout_view, name="logout"),
    path("profile/", profile_view, name="profile"),
    path("profile/addresses/save/", save_address_view, name="save_address"),
    path("profile/addresses/<int:address_id>/edit/", save_address_view, name="edit_address"),
    path("profile/addresses/<int:address_id>/default/", set_default_address_view, name="set_default_address"),
    path("profile/addresses/<int:address_id>/delete/", delete_address_view, name="delete_address"),
]
