"""Admin registrations for the dashboard app."""

from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    """Django admin view for in-app Notification records."""

    list_display = ("id", "user", "category", "title", "is_read", "created_at")
    list_filter = ("category", "is_read", "created_at")
    search_fields = ("title", "message", "user__username", "user__email")
    list_select_related = ("user",)
    readonly_fields = ("created_at",)
