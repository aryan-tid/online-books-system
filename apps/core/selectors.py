"""Cross-app state for browser revalidation."""

from django.utils.crypto import salted_hmac

from apps.reading.models import Wishlist


def parse_visible_book_ids(raw: str | None, limit: int = 100) -> list[int] | None:
    """Parse an optional comma-separated list of visible book IDs for scoped state fetches."""
    if raw is None or not raw.strip():
        return None
    ids: list[int] = []
    for part in raw.split(","):
        cleaned = part.strip()
        if cleaned.isascii() and cleaned.isdigit():
            val = int(cleaned)
            if val > 0:
                ids.append(val)
        if len(ids) >= limit:
            break
    return ids


def get_wishlist_ids(user, *, book_ids=None):
    if not user.is_authenticated:
        return []
    qs = Wishlist.objects.filter(user=user)
    if book_ids is not None:
        if not book_ids:
            return []
        qs = qs.filter(book_id__in=book_ids)
    return list(qs.values_list("book_id", flat=True))


def browser_identity(request):
    """Bind rendered pages to the current session without exposing its key."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {"identity": "guest"}
    data = f"{request.session.session_key}:{user.pk}:{user.role}:{user.is_superuser}:{user.display_name}"
    return {"identity": salted_hmac("leaf.browser", data, algorithm="sha256").hexdigest()}
