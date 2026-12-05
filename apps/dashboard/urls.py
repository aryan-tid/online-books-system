"""URL routes for the dashboard application."""

from django.urls import path

from .views import styleguide_home

app_name = "dashboard"

urlpatterns = [
    path("", styleguide_home, name="home"),
]
