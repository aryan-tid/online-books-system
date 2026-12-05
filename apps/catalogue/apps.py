from django.apps import AppConfig


class CatalogueConfig(AppConfig):
    """Configuration for the book catalogue application."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.catalogue"
