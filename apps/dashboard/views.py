"""Thin HTTP controllers for dashboard & Thread 1 UI Styleguide preview."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from .selectors import get_styleguide_preview_context


def styleguide_home(request: HttpRequest) -> HttpResponse:
    """Render the temporary Thread 1 UI Styleguide & Component Preview page."""
    context = get_styleguide_preview_context()
    return render(request, "dashboard/styleguide.html", context)
