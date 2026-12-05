"""Admin registrations for catalogue models."""

from django.contrib import admin

from .models import Author, Book, Genre, Review


@admin.register(Genre)
class GenreAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    search_fields = ("name",)


@admin.register(Author)
class AuthorAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(Book)
class BookAdmin(admin.ModelAdmin):
    list_display = ("title", "author", "genre", "isbn", "price", "stock", "is_in_stock")
    list_filter = ("genre", "language")
    search_fields = ("title", "isbn", "author__name", "publisher_name")
    prepopulated_fields = {"slug": ("title",)}
    autocomplete_fields = ("author", "genre")


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("book", "user", "rating", "created_at")
    list_filter = ("rating", "created_at")
    search_fields = ("book__title", "user__username", "comment")
