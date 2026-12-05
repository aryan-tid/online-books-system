# AGENTS.md — Online Books System Engineering & Design Rules

This repository implements the **Online Books System** (Python 3.12+, Django, PostgreSQL, HTML5, Vanilla CSS3, Vanilla ES6+).  
Every thread and contributor MUST treat this document as the **Single Source of Truth (SSOT)** for architecture, database integrity, styling, and UI patterns.

---

## 1. 4-Layer Django Architecture (Backend SSOT)

Every Django app inside `apps/` (`accounts`, `catalogue`, `reading`, `orders`, `dashboard`) follows a strict four-layer separation:

1. **`models.py` — Schema & Domain Properties**
   - Defines all database tables, fields, relationships, database `CheckConstraint`s, `UniqueConstraint`s, and indexes.
   - Exposes `@property` helpers for derived domain state (e.g., `Book.is_in_stock`, `Book.is_low_stock`, `Cart.total_amount`, `Cart.total_items`, `CartItem.sub_total`, `OrderItem.line_total`).
   - **Rule:** Never duplicate calculated fields, stock checks, or derived formulas inside views, templates, or JavaScript.

2. **`services.py` — State-Changing Business Logic**
   - Owns all writes and mutations: cart add/update/remove, atomic checkout and order placement, payment record creation, stock decrement, wishlist/reading-list transitions, review creation, and profile/goal updates.
   - **Rule:** Wrap all multi-table writes (such as order placement + order items + payment + stock decrement + cart clearing) in `django.db.transaction.atomic()`.
   - Raise explicit domain exceptions or Django `ValidationError` rather than returning silent failures.

3. **`selectors.py` — Read Queries & Aggregations**
   - Owns all non-trivial read queries, search/filter pipelines, personalized recommendations, reading-dashboard analytics, and admin reporting aggregations.
   - **Rule:** Always optimize queries with `select_related()` / `prefetch_related()` and `annotate()` / `aggregate()`. Avoid N+1 queries in templates and loops.

4. **`views.py` — Thin Controllers ONLY (<25 lines per view)**
   - Validate request input (forms/query params), verify permissions/auth, call a `selector` or `service`, and return `render(...)`, `redirect(...)`, or `JsonResponse(...)`.
   - **Rule:** Never write raw ORM business logic, multi-step mutations, or complex `.filter().annotate()` chains directly inside `views.py`. Keep every view function/method strictly under 25 lines.

---

## 2. Frontend & Design Token SSOT

1. **Design Tokens (`static/css/tokens.css`)**
   - All colors, font families, type scale (`--text-h1`, `--text-h2`, `--text-h3` via `clamp()`), spacing scale, `--container-pad`, motion tokens (`--ease-editorial`, `--duration-fast`, `--duration-base`, `--duration-slow`), radii, borders, and shadows MUST live in `static/css/tokens.css` under `:root`.
   - **STRICT RULE:** Never write raw hex codes (`#...`), `rgb(...)`, `rgba(...)`, `hsl(...)`, or `hsla(...)` inside `base.css`, `components.css`, `motion.css`, or any page-specific CSS file. Always reference `var(--token-name)`.

2. **No Inline Styles or Inline Scripts**
   - **STRICT RULE:** Never use inline `style="..."` attributes, `<style>` blocks, or inline `<script>` tags inside HTML templates (including event handlers like `onclick="..."`).
   - All styles belong in `static/css/` and all scripts belong in `static/js/`.

3. **Reusable Component Partials (`templates/components/`)**
   - All recurring UI elements (book cards, star ratings, status badges, empty states, pagination, flash alerts/messages) MUST live in `templates/components/` as reusable Django partials included via `{% include "components/_name.html" with ... %}`.
   - Never copy-paste card markup, badge markup, or star-rating loops across feature templates.

4. **Centralized JS Event Delegation (`static/js/`)**
   - All interactive DOM behaviors (cart updates, wishlist toggles, toast dismissals, mobile nav toggle, dropdowns, modals, filter submissions) MUST use `data-action="..."` attributes and centralized event delegation on `document` inside `static/js/`.
   - Use the shared `apiFetch()` and CSRF helpers in `static/js/core.js`.

5. **Mobile-First `350px` Responsive Architecture**
   - **Zero Horizontal Overflow:** `html, body` enforce `overflow-x: clip`, and all flex/grid children MUST keep `min-width: 0` with `overflow-wrap: anywhere` on long titles/codes so layouts never break down to `350px` width.
   - **Fluid Scale:** Use `--text-h1`, `--text-h2`, `--text-h3`, and `--container-pad` (`clamp()`) rather than fixed mobile breakpoints for typography and outer gutters.
   - **Navigation & Grids:** Below `768px`, collapse primary links into the accessible mobile nav drawer (`data-action="toggle-mobile-nav"`). Use `.book-grid` so `350px–480px` renders compact horizontal book cards and desktop renders a spacious multi-column grid (`minmax(240px, 1fr)`).
   - **Touch Targets:** Keep interactive buttons, inputs, nav links, and icon toggles at `min-height: 44px` (`var(--touch-target-min)`) under `@media (pointer: coarse)`.

6. **Animation & Input-Device SSOT (`static/css/motion.css`)**
   - **Hardware-Accelerated Only:** Animate only `transform` and `opacity` (plus lightweight color/border shifts) so scrolling and transitions never trigger layout reflow.
   - **Scroll Reveal:** Add `data-reveal` (and optional `data-reveal-delay="1".."8"`) on sections or grid cards; the single `IntersectionObserver` in `static/js/core.js` reveals and unobserves elements once visible.
   - **Cursor vs. Touch Separation:**
     - Put all `:hover` elevation, cover tilt, and underline slides exclusively inside `@media (hover: hover) and (pointer: fine)`.
     - Put tactile press feedback (`:active { transform: scale(0.97); }`) inside `@media (hover: none) and (pointer: coarse)` and never leave sticky `:hover` rules active on touch devices.
   - **Reduced Motion:** Always honor `@media (prefers-reduced-motion: reduce)` with instant non-animated states.

---

## 3. Anti-AI-Slop Aesthetic Rules ("Warm Archival Paper & Ink")

- **Tactile Independent-Bookstore Aesthetic:** The UI must feel like a calm, editorial, physical bookshop—warm archival paper, deep ink typography, and British racing green / burnt amber accents.
- **Forbidden Visual Patterns:**
  - **NEVER** use pure `#FFFFFF` as the main page background (`--bg-canvas` is `#FAF7F2`).
  - **NEVER** use pure `#000000` for body text (`--text-primary` is `#1C1917`).
  - **NEVER** use generic SaaS blue (`#3B82F6`), neon gradients, or heavy blurry drop shadows.
- **Preferred Surfaces & Depth:**
  - Use crisp `1px solid var(--border-subtle)` or `var(--border-strong)` borders for cards, inputs, and panels.
  - Use `--shadow-book` exclusively on book cover thumbnails, paired with subtle left-edge book-spine styling.
  - Typography pairs editorial serif (`Fraunces`) for display headings/book titles with crisp geometric sans (`Plus Jakarta Sans`) for UI controls and metadata.

---

## 4. Database & Migration Discipline

- Default database configuration uses PostgreSQL via `DATABASE_URL`, with an automatic SQLite fallback **only** when `DATABASE_URL` is unset for local development.
- Enforce data integrity at the database level with `CheckConstraint`, `UniqueConstraint`, and `on_delete` policies (`PROTECT` for historical order items referencing books, `CASCADE` for user-owned transient items).
- Always run `python manage.py makemigrations --check --dry-run` and `python manage.py check` before completing any backend change.
