from django.apps import AppConfig


class DashboardConfig(AppConfig):
    """Configuration for user reading dashboard and admin reports."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.dashboard"
