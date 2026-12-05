"""Admin registrations for wishlist and reading list models."""

from django.contrib import admin

from .models import ReadingList, Wishlist


@admin.register(Wishlist)
class WishlistAdmin(admin.ModelAdmin):
    list_display = ("user", "book", "added_at")
    list_filter = ("added_at",)
    search_fields = ("user__username", "book__title")


@admin.register(ReadingList)
class ReadingListAdmin(admin.ModelAdmin):
    list_display = ("user", "book", "status", "updated_at", "completed_at")
    list_filter = ("status", "updated_at")
    search_fields = ("user__username", "book__title")
