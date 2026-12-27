"""URL routes for core state revalidation and security reporting endpoints."""

from django.urls import path

from .views import csp_report_view, state_view

app_name = "core"

urlpatterns = [
    path("state/", state_view, name="state"),
    path("csp-report/", csp_report_view, name="csp_report"),
]
