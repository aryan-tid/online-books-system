"""Admin registrations for the accounts app."""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User, UserAddress


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """Admin interface for custom User model."""

    list_display = ("username", "email", "role", "annual_reading_goal", "is_staff", "is_active")
    list_filter = ("role", "is_staff", "is_active")
    search_fields = ("username", "email", "first_name", "last_name")
    filter_horizontal = ("favorite_genres", "groups", "user_permissions")
    fieldsets = BaseUserAdmin.fieldsets + (
        (
            "Online Books Profile",
            {"fields": ("role", "address", "annual_reading_goal", "favorite_genres")},
        ),
    )


@admin.register(UserAddress)
class UserAddressAdmin(admin.ModelAdmin):
    """Admin interface for saved customer delivery addresses."""

    list_display = ("user", "label", "recipient_name", "phone_number", "city", "pincode", "is_default")
    list_filter = ("is_default", "state")
    search_fields = ("user__username", "recipient_name", "phone_number", "city", "pincode")
