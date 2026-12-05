"""Read-only queries and reporting aggregations for dashboards."""

from decimal import Decimal


def get_styleguide_preview_context() -> dict:
    """Provide static sample objects for the Thread 1 UI Styleguide & Component Preview."""
    sample_books = [
        {
            "title": "The Pragmatic Programmer",
            "slug": "the-pragmatic-programmer",
            "author": {"name": "David Thomas & Andrew Hunt"},
            "genre": {"name": "Programming"},
            "price": Decimal("699.00"),
            "stock": 14,
            "is_in_stock": True,
            "is_low_stock": False,
            "avg_rating": 4.8,
            "review_count": 42,
            "display_cover": "",
            "spine_label": "PP",
        },
        {
            "title": "Designing Data-Intensive Applications",
            "slug": "designing-data-intensive-applications",
            "author": {"name": "Martin Kleppmann"},
            "genre": {"name": "Systems"},
            "price": Decimal("1249.00"),
            "stock": 3,
            "is_in_stock": True,
            "is_low_stock": True,
            "avg_rating": 4.9,
            "review_count": 87,
            "display_cover": "",
            "spine_label": "DDIA",
        },
        {
            "title": "The Shadow of the Wind",
            "slug": "the-shadow-of-the-wind",
            "author": {"name": "Carlos Ruiz Zafon"},
            "genre": {"name": "Fiction"},
            "price": Decimal("450.00"),
            "stock": 0,
            "is_in_stock": False,
            "is_low_stock": False,
            "avg_rating": 4.5,
            "review_count": 19,
            "display_cover": "",
            "spine_label": "SW",
        },
    ]

    color_tokens = [
        {"name": "--bg-canvas", "hex": "#FAF7F2", "role": "Warm archival paper background", "swatch_class": "swatch-canvas"},
        {"name": "--bg-surface", "hex": "#FFFFFF", "role": "Card & elevated surface", "swatch_class": "swatch-surface"},
        {"name": "--bg-subtle", "hex": "#F1ECE1", "role": "Secondary panel & table header", "swatch_class": "swatch-subtle"},
        {"name": "--text-primary", "hex": "#1C1917", "role": "Deep archival ink body text", "swatch_class": "swatch-ink"},
        {"name": "--text-secondary", "hex": "#57534E", "role": "Supporting copy & authors", "swatch_class": "swatch-secondary"},
        {"name": "--accent-primary", "hex": "#1E4D3B", "role": "British racing green primary CTA", "swatch_class": "swatch-accent-primary"},
        {"name": "--accent-secondary", "hex": "#B45309", "role": "Burnt amber editorial highlight", "swatch_class": "swatch-accent-secondary"},
        {"name": "--rating-star", "hex": "#D97706", "role": "Star rating fill", "swatch_class": "swatch-rating"},
    ]

    return {
        "sample_books": sample_books,
        "color_tokens": color_tokens,
    }
