"""Editorial SVG book cover generator shared by seeders and admin book creation."""

from __future__ import annotations

import base64
import html
import re
import textwrap

_XML_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean_svg_text(value: str) -> str:
    """Strip invalid XML 1.0 control characters before XML/HTML escaping."""
    return _XML_CONTROL_CHARS_RE.sub("", str(value or ""))

GENRE_PALETTES = {
    "programming": {
        "bg": "#1E4D3B",
        "band": "#163A2C",
        "accent": "#E8D5B5",
        "text": "#FAF7F2",
        "muted": "#CBE0D5",
    },
    "fiction": {
        "bg": "#6B2D26",
        "band": "#4F1F1A",
        "accent": "#F3D9B1",
        "text": "#FAF7F2",
        "muted": "#E8CFCB",
    },
    "education": {
        "bg": "#274156",
        "band": "#1B2E3D",
        "accent": "#E6CFA8",
        "text": "#FAF7F2",
        "muted": "#C8D6E2",
    },
    "self-help": {
        "bg": "#8C4A19",
        "band": "#693610",
        "accent": "#FAF0DC",
        "text": "#FAF7F2",
        "muted": "#F0D8C2",
    },
    "competitive-examinations": {
        "bg": "#3A3632",
        "band": "#272421",
        "accent": "#D99B4E",
        "text": "#FAF7F2",
        "muted": "#D6CCBC",
    },
    "software-engineering": {
        "bg": "#1E4D3B",
        "band": "#163A2C",
        "accent": "#E8D5B5",
        "text": "#FAF7F2",
        "muted": "#CBE0D5",
    },
    "indian-literature": {
        "bg": "#6B2D26",
        "band": "#4F1F1A",
        "accent": "#F3D9B1",
        "text": "#FAF7F2",
        "muted": "#E8CFCB",
    },
    "self-help-productivity": {
        "bg": "#8C4A19",
        "band": "#693610",
        "accent": "#FAF0DC",
        "text": "#FAF7F2",
        "muted": "#F0D8C2",
    },
    "history-biography": {
        "bg": "#2B3A4A",
        "band": "#1E2935",
        "accent": "#E6CFA8",
        "text": "#FAF7F2",
        "muted": "#CBD5DF",
    },
    "science-cosmos": {
        "bg": "#1F364D",
        "band": "#152536",
        "accent": "#E8C58E",
        "text": "#FAF7F2",
        "muted": "#C8D6E5",
    },
    "business-economics": {
        "bg": "#3F4A2C",
        "band": "#2D361F",
        "accent": "#EAD4A4",
        "text": "#FAF7F2",
        "muted": "#D4DEC6",
    },
    "philosophy-stoicism": {
        "bg": "#4E3B31",
        "band": "#382922",
        "accent": "#EAD6B8",
        "text": "#FAF7F2",
        "muted": "#D9CBBF",
    },
    "mystery-thrillers": {
        "bg": "#4A2535",
        "band": "#341925",
        "accent": "#E8C5A0",
        "text": "#FAF7F2",
        "muted": "#DAC1CB",
    },
    "design-creativity": {
        "bg": "#204A4A",
        "band": "#153434",
        "accent": "#F0D8B4",
        "text": "#FAF7F2",
        "muted": "#C5DADA",
    },
}


def build_book_cover_data_uri(
    title: str,
    author_name: str,
    genre_slug: str,
    genre_name: str,
    isbn: str,
) -> str:
    """Build a crisp 200x300 (2:3) editorial SVG cover encoded as a data URI."""
    palette = GENRE_PALETTES.get(genre_slug, GENRE_PALETTES["programming"])
    clean_title = _clean_svg_text(title)
    wrapped_lines = textwrap.wrap(clean_title, width=15)[:4]
    if len(wrapped_lines) == 4 and len(" ".join(wrapped_lines)) < len(clean_title):
        wrapped_lines[3] = wrapped_lines[3][:12].rstrip() + "..."

    title_tspans = "".join(
        f'<tspan x="24" dy="{"0" if idx == 0 else "20"}">{html.escape(line)}</tspan>'
        for idx, line in enumerate(wrapped_lines)
    )
    safe_genre = html.escape(_clean_svg_text(genre_name).upper())
    if len(safe_genre) > 22:
        safe_genre = safe_genre[:19].rstrip() + "..."
    safe_author = html.escape(_clean_svg_text(author_name))
    safe_isbn = html.escape(f"ISBN {_clean_svg_text(isbn)[-4:]}")

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 300" width="200" height="300" role="img" aria-label="{html.escape(clean_title)}">
  <rect width="200" height="300" fill="{palette['bg']}"/>
  <rect x="0" y="0" width="14" height="300" fill="{palette['band']}"/>
  <rect x="20" y="16" width="164" height="268" fill="none" stroke="{palette['accent']}" stroke-opacity="0.45" stroke-width="1.1"/>
  <line x1="24" y1="50" x2="178" y2="50" stroke="{palette['accent']}" stroke-opacity="0.6" stroke-width="1"/>
  <text x="24" y="38" fill="{palette['accent']}" font-family="Plus Jakarta Sans, Arial, sans-serif" font-size="7.5" font-weight="700" letter-spacing="0.6">{safe_genre}</text>
  <text x="24" y="92" fill="{palette['text']}" font-family="Georgia, serif" font-size="16.5" font-weight="700">{title_tspans}</text>
  <circle cx="102" cy="204" r="15" fill="none" stroke="{palette['accent']}" stroke-opacity="0.5" stroke-width="1.1"/>
  <path d="M95 204h14M102 197v14" stroke="{palette['accent']}" stroke-opacity="0.6" stroke-width="1.1"/>
  <line x1="24" y1="244" x2="178" y2="244" stroke="{palette['accent']}" stroke-opacity="0.45" stroke-width="1"/>
  <text x="24" y="262" fill="{palette['text']}" font-family="Plus Jakarta Sans, Arial, sans-serif" font-size="10" font-weight="600">{safe_author[:23]}</text>
  <text x="24" y="276" fill="{palette['muted']}" font-family="monospace" font-size="7.5" letter-spacing="0.6">LEAF &amp; SPINE · {safe_isbn}</text>
</svg>"""
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"
