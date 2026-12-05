"""Role-based access control decorators for the custom Admin Operations Portal."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse


def admin_role_required(view_func: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Require an authenticated user with ADMIN role or staff privileges."""

    @wraps(view_func)
    def _wrapped(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            login_url = reverse(settings.LOGIN_URL)
            return redirect(f"{login_url}?next={request.get_full_path()}")
        if not (user.is_admin_role or user.is_staff):
            return render(request, "dashboard/forbidden.html", status=403)
        return view_func(request, *args, **kwargs)

    return _wrapped
