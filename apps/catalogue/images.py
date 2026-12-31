"""Normalize raster cover uploads and offline imports before persistence."""

from io import BytesIO

from django.core.exceptions import ValidationError
from PIL import Image, ImageOps

MAX_BYTES = 2 * 1024 * 1024


def normalized_cover(raw: bytes) -> bytes:
    if len(raw) > MAX_BYTES:
        raise ValidationError("Cover image must be 2 MB or smaller.")
    try:
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as source:
            if max(source.size) > 5000 or source.width * source.height > 12_000_000 or getattr(source, "is_animated", False):
                raise ValidationError("Use a still image up to 5000 pixels per side and 12 megapixels.")
            source.thumbnail((1600, 2400))
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.info.clear()
            output = BytesIO()
            image.save(output, "JPEG", quality=88, optimize=True)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValidationError("Use a valid JPEG, PNG or WebP image.") from exc
    if output.tell() > MAX_BYTES:
        raise ValidationError("Please use a smaller cover image.")
    return output.getvalue()
