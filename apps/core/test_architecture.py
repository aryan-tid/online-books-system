"""AST, template, stylesheet, and rendered-HTML architecture compliance tests."""

from __future__ import annotations

import ast
import re
from collections import Counter
from html.parser import HTMLParser
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.catalogue.models import Book
from apps.orders.services import add_to_cart

User = get_user_model()
ROOT = Path(settings.BASE_DIR)

ORM_ATTRS = frozenset({
    "objects",
    "filter",
    "exclude",
    "annotate",
    "aggregate",
    "select_related",
    "prefetch_related",
    "values",
    "values_list",
    "get_or_create",
    "update_or_create",
    "bulk_create",
    "bulk_update",
})
ALLOWED_NON_ORM_RECEIVERS = frozenset({"errors", "cleaned_data", "data", "session", "headers", "GET", "POST", "FILES"})
CSS_LITERAL_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab|color-mix)\s*\(", re.I)
INLINE_STYLE_RE = re.compile(r"""\sstyle\s*=""", re.I)
STYLE_TAG_RE = re.compile(r"<style\b", re.I)
SCRIPT_TAG_RE = re.compile(r"<script\b[^>]*>", re.I)
EVENT_HANDLER_RE = re.compile(r"""(?<=[\s"'/])on[a-z]+\s*=""", re.I)


def find_duplicate_service_defs(source: str) -> list[str]:
    """Return top-level function or class names defined more than once."""
    tree = ast.parse(source)
    counts = Counter(
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    )
    return sorted(name for name, count in counts.items() if count > 1)


def find_long_view_functions(source: str, max_lines: int = 24) -> list[tuple[str, int]]:
    """Return (name, line_count) for view functions exceeding max_lines including decorators."""
    tree = ast.parse(source)
    offenders: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = min([dec.lineno for dec in node.decorator_list] + [node.lineno])
            span = node.end_lineno - start + 1
            if span > max_lines:
                offenders.append((node.name, span))
    return offenders


def _receiver_name(expr: ast.AST) -> str:
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        return expr.attr
    return ""


def find_direct_orm_calls_in_views(source: str) -> list[tuple[int, str]]:
    """Flag direct ORM manager or queryset method calls inside view modules."""
    tree = ast.parse(source)
    offenders: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or node.attr not in ORM_ATTRS:
            continue
        receiver = _receiver_name(node.value)
        if node.attr == "objects":
            offenders.append((node.lineno, f"{receiver}.objects"))
        elif node.attr == "values" and receiver in ALLOWED_NON_ORM_RECEIVERS:
            continue
        elif node.attr == "values" and isinstance(node.value, ast.Attribute) and node.value.attr == "errors":
            continue
        elif isinstance(node.value, ast.Attribute) and node.value.attr in {"objects", "Status", "Role", "PaymentMethod"}:
            offenders.append((node.lineno, f"{receiver}.{node.attr}"))
        elif node.attr in {
            "filter",
            "exclude",
            "annotate",
            "aggregate",
            "select_related",
            "prefetch_related",
            "values_list",
            "get_or_create",
            "update_or_create",
            "bulk_create",
            "bulk_update",
        }:
            offenders.append((node.lineno, f"{receiver}.{node.attr}"))
    return offenders


def find_raw_css_colors(source: str) -> list[str]:
    """Return raw color literals after stripping CSS comments."""
    stripped = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return CSS_LITERAL_RE.findall(stripped)


def find_template_violations(source: str) -> list[str]:
    """Flag inline styles, <style>, non-nonce/inline <script>, and on*= event handlers."""
    # Strip Django tags/comments when checking attributes to avoid matching data-* or template strings.
    cleaned = re.sub(r"\{#.*?#\}", "", source, flags=re.S)
    cleaned = re.sub(r"\{%.*?%\}", "", cleaned, flags=re.S)
    issues: list[str] = []
    if STYLE_TAG_RE.search(cleaned):
        issues.append("<style> tag")
    if INLINE_STYLE_RE.search(cleaned):
        issues.append("inline style attribute")
    for match in SCRIPT_TAG_RE.finditer(cleaned):
        tag = match.group(0)
        if not re.search(r'\bsrc\s*=', tag, re.I) or not re.search(r'\bnonce\s*=', tag, re.I):
            issues.append(f"disallowed script tag: {tag}")
    for tag_match in re.finditer(r"<[a-z][^>]*>", cleaned, re.I | re.S):
        if EVENT_HANDLER_RE.search(tag_match.group(0)):
            issues.append(f"inline event handler: {tag_match.group(0)[:60]}")
    return issues


class _RenderedDomInspector(HTMLParser):
    """Collect duplicate IDs, broken label targets, and inert JSON data blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.label_fors: list[str] = []
        self.json_scripts: list[str] = []
        self.executable_inline_scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if "id" in attr_map and attr_map["id"]:
            self.ids.append(attr_map["id"])
        if tag.lower() == "label" and attr_map.get("for"):
            self.label_fors.append(attr_map["for"])
        if tag.lower() == "script":
            script_type = attr_map.get("type", "").lower()
            if script_type == "application/json":
                self.json_scripts.append(attr_map.get("id", ""))
            elif not attr_map.get("src") or not attr_map.get("nonce"):
                self.executable_inline_scripts.append(attr_map.get("src", "<inline>"))


def inspect_rendered_html(html: str) -> dict[str, list[str]]:
    """Return duplicate IDs, dangling label targets, and script metadata from rendered HTML."""
    inspector = _RenderedDomInspector()
    inspector.feed(html)
    id_counts = Counter(inspector.ids)
    id_set = set(inspector.ids)
    return {
        "duplicate_ids": sorted(i for i, count in id_counts.items() if count > 1),
        "broken_labels": sorted(target for target in inspector.label_fors if target not in id_set),
        "json_scripts": inspector.json_scripts,
        "executable_inline_scripts": inspector.executable_inline_scripts,
    }


class ArchitectureEnforcementSelfTest(TestCase):
    """Verify scanners catch violations without flagging valid constructs."""

    def test_duplicate_service_detector(self) -> None:
        self.assertEqual(find_duplicate_service_defs("def alpha():\n    pass\ndef alpha():\n    pass\n"), ["alpha"])
        self.assertEqual(find_duplicate_service_defs("def alpha():\n    pass\ndef beta():\n    pass\n"), [])

    def test_view_length_detector_counts_decorators(self) -> None:
        body = "\n".join(["    x = 1"] * 22)
        sample = f"@login_required\n@require_POST\ndef too_long(request):\n{body}\n"
        self.assertEqual(find_long_view_functions(sample), [("too_long", 25)])
        ok_body = "\n".join(["    x = 1"] * 21)
        ok_sample = f"@login_required\n@require_POST\ndef fits(request):\n{ok_body}\n"
        self.assertEqual(find_long_view_functions(ok_sample), [])

    def test_view_orm_detector_ignores_form_errors_values(self) -> None:
        self.assertEqual(find_direct_orm_calls_in_views("form.errors.values()"), [])
        self.assertEqual(find_direct_orm_calls_in_views("data = request.POST.values()"), [])
        offenders = find_direct_orm_calls_in_views("Book.objects.filter(stock__gt=0)")
        self.assertTrue(any("objects" in item[1] for item in offenders))

    def test_template_detector_allows_nonce_external_and_data_attrs(self) -> None:
        safe = '<button data-action="toggle-theme" data-on-click="ok">Go</button><script src="/s.js" nonce="{{ csp_nonce }}"></script>'
        self.assertEqual(find_template_violations(safe), [])
        bad = '<div style="color:red" onclick="x()"><script>alert(1)</script></div>'
        self.assertEqual(len(find_template_violations(bad)), 3)

    def test_raw_css_color_detector_ignores_comments(self) -> None:
        self.assertEqual(find_raw_css_colors("/* #FFFFFF rgba(0,0,0,0.5) */ .a { color: var(--text-primary); }"), [])
        self.assertEqual(find_raw_css_colors(".a { color: #FFFFFF; background: rgba(0,0,0,0.1); }"), ["#FFFFFF", "rgba("])


class RepositoryArchitectureTests(TestCase):
    """Enforce AGENTS.md constraints across all source modules, assets, and templates."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("load_demo_data", stdout=StringIO())

    def test_no_duplicate_service_definitions(self) -> None:
        for path in sorted((ROOT / "apps").glob("*/services.py")):
            self.assertEqual(find_duplicate_service_defs(path.read_text(encoding="utf-8")), [], str(path))

    def test_all_view_functions_under_25_lines_and_no_direct_orm(self) -> None:
        for path in sorted((ROOT / "apps").glob("*/views.py")):
            source = path.read_text(encoding="utf-8")
            self.assertEqual(find_long_view_functions(source, max_lines=24), [], str(path))
            self.assertEqual(find_direct_orm_calls_in_views(source), [], str(path))

    def test_no_raw_colors_outside_tokens_css(self) -> None:
        for path in sorted((ROOT / "static" / "css").glob("*.css")):
            if path.name == "tokens.css":
                continue
            self.assertEqual(find_raw_css_colors(path.read_text(encoding="utf-8")), [], str(path))

    def test_no_inline_styles_scripts_or_event_handlers_in_templates(self) -> None:
        for path in sorted((ROOT / "templates").rglob("*.html")):
            self.assertEqual(find_template_violations(path.read_text(encoding="utf-8")), [], str(path))

    def test_rendered_pages_have_unique_ids_and_valid_labels(self) -> None:
        reader = User.objects.get(username="reader")
        admin = User.objects.get(username="admin")
        book = Book.objects.get(slug="dont-make-me-think")
        add_to_cart(reader, book.pk, quantity=1)
        customer_routes = [
            reverse("catalogue:home"),
            reverse("catalogue:book_list"),
            reverse("catalogue:book_detail", args=[book.slug]),
            reverse("catalogue:genre_list"),
            reverse("catalogue:author_list"),
            reverse("reading:my_library"),
            reverse("accounts:profile"),
            reverse("orders:cart"),
            reverse("orders:checkout"),
            reverse("orders:order_list"),
        ]
        self.client.force_login(reader)
        for route in customer_routes:
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200, route)
            report = inspect_rendered_html(res.content.decode("utf-8"))
            self.assertEqual(report["duplicate_ids"], [], route)
            self.assertEqual(report["broken_labels"], [], route)
            self.assertEqual(report["executable_inline_scripts"], [], route)
            if route == reverse("catalogue:book_detail", args=[book.slug]):
                # Record inert JSON data block decision (see Step 3.9).
                self.assertEqual(report["json_scripts"], ["book-jsonld"])

        self.client.force_login(admin)
        for route in [
            reverse("dashboard:manage_overview"),
            reverse("dashboard:manage_books"),
            reverse("dashboard:manage_orders"),
            reverse("dashboard:manage_users"),
            reverse("dashboard:manage_genres"),
            reverse("dashboard:manage_authors"),
            reverse("dashboard:manage_promotions"),
        ]:
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200, route)
            report = inspect_rendered_html(res.content.decode("utf-8"))
            self.assertEqual(report["duplicate_ids"], [], route)
            self.assertEqual(report["broken_labels"], [], route)
            self.assertEqual(report["executable_inline_scripts"], [], route)
