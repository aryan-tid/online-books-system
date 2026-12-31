"""Authorization and throttling shared by operations portal endpoints."""

from functools import wraps

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import render

from apps.core.ratelimit import rate_limit


def admin_role_required(view_func=None, *, permission=None):
    """Require portal membership and any additional action-specific permission."""
    def decorate(view):
        limited = rate_limit("manage", limit=60, window_seconds=60)(view)

        @wraps(view)
        def wrapped(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if (not user.is_admin_role or (settings.REQUIRE_ADMIN_OTP and not user.is_verified())
                    or (permission and not user.has_perm(permission))):
                return render(request, "dashboard/forbidden.html", status=403)
            return limited(request, *args, **kwargs)

        return wrapped

    return decorate(view_func) if view_func else decorate
