"""AppConfig for shared core utilities and validators."""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Configuration for the shared core package."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
