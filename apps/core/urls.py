"""URL routes for core state revalidation endpoints."""

from django.urls import path

from .views import state_view

app_name = "core"

urlpatterns = [
    path("state/", state_view, name="state"),
]
