"""URL routes for the catalogue application."""

from django.urls import path

from .views import (
    author_detail_view,
    book_detail_view,
    book_list_view,
    genre_detail_view,
    home_view,
    submit_review_view,
)

app_name = "catalogue"

urlpatterns = [
    path("", home_view, name="home"),
    path("books/", book_list_view, name="book_list"),
    path("books/<slug:slug>/", book_detail_view, name="book_detail"),
    path("books/<slug:slug>/review/", submit_review_view, name="submit_review"),
    path("genres/<slug:slug>/", genre_detail_view, name="genre_detail"),
    path("authors/<int:author_id>/", author_detail_view, name="author_detail"),
]
