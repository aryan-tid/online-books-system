from django.apps import AppConfig


class OrdersConfig(AppConfig):
    """Configuration for shopping cart, orders, and payments."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.orders"
