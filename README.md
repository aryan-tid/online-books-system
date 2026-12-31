<p align="center">
  <img src="static/images/logo.svg" alt="Leaf &amp; Spine Logo" width="64" height="64">
</p>

# Leaf & Spine — Online Books System

A full-stack editorial online bookstore, personal reading tracker, promotions engine, and custom admin operations portal built with **Python 3.12+**, **Django**, **PostgreSQL**, **HTML5**, **Vanilla CSS3**, and **Vanilla ES6+**.

Designed around a tactile independent-bookshop aesthetic (*Warm Archival Paper & Deep Ink* in light mode, *Obsidian & Emerald* in dark mode), the application includes a fully offline, reproducible 70-book demo dataset with locally cached cover images and one-command deployment scripts for Google Cloud Platform (GCP) VMs.

---

## Key Features

### 1. Storefront & Book Catalogue (`apps/catalogue`)
- **Curated Storefront:** Editorial hero, featured books, genre highlights, active storefront promo strip, and personalized recommendations.
- **Search & Discovery:** Case-insensitive substring filtering (`icontains`) across title, author, ISBN-13, and description; live search suggestions (`/books/suggest/`); multi-criteria filtering by genre, author, price range, and in-stock status; sorting (`newest`, `price_asc`, `price_desc`, `rating`); paginated directories, shelves, and reviews (`12` books/genres, `24` authors, `10` reviews per page) with elided page links.
- **Directories & Detail Views:** Dedicated genre and author directory pages (with SQL-bounded top-3 cover previews per displayed genre), book detail pages with rating breakdown bars, customer reviews with purchase and reading badges (`1–5` stars), related titles, and instant cart/wishlist/shelf controls.
- **Offline Cover Pipeline:** Book covers stored locally under `static/images/covers/` with generated **AVIF & WebP** `<picture>` derivatives (`optimize_covers`) resolved independently through Django's staticfiles storage, hero LCP priority on the lead cover only, lazy loading below the fold, and an automatic deterministic 2:3 SVG cover fallback (`apps/catalogue/covers.py`).

Displayed prices, suggestions, range filters and sorting use the best eligible offer before coupons. A Verified Purchase badge requires a delivered order with simulated payment. Marked as Read reflects a reader’s own shelf.

### 2. Customer Accounts & Address Book (`apps/accounts`)
- **Authentication & Profiles:** Custom `User` model (`CUSTOMER` / `ADMIN` roles), registration, login/logout, favorite genre selection, and annual reading goal targets (`1–365` books).
- **Multi-Address Book:** Multiple saved delivery addresses (`Home`, `Office`, `Hostel`, etc.) with Indian mobile (`+91` / 10-digit) and 6-digit PIN validation, optimistic concurrency checks, and default-address synchronization.

Customers can change their password while signed in or request a one-hour reset link. Registration requests email confirmation. Existing accounts keep their sign-in addresses and can confirm them from Profile. An email change requires the current password and confirmation from the new inbox. Only the latest confirmation link works.

### 3. Personal Reading Library & Wishlist (`apps/reading`)
- **My Library Dashboard:** Tabbed shelf manager (`Overview`, `Reading`, `Want to Read`, `Completed`, `Wishlist`) with 4-item overview previews and 12-item paginated shelf/wishlist tabs.
- **Goal & Analytics Tracking:** Annual reading goal progress bar (updated independently via lightweight AJAX partial), SQL-aggregated total pages read, completed-this-year counter (`Asia/Kolkata` boundary), and genre breakdown charts.
- **AJAX Toggles:** Instant wishlist and reading-status updates (`WANT_TO_READ`, `READING`, `COMPLETED`) with real-time goal recalculation.

### 4. Cart, Promotions, Checkout & Orders (`apps/orders`)
**All payments are academic simulations in every environment, including production.** No payment credentials, transfers or real refunds are involved. Card and UPI record a simulation at checkout. COD remains pending until simulated delivery. Reports show order values, not bank settlements.

- **Persistent Cart & Atomic Checkout:** Row-level database locking (`select_for_update()`) inside `transaction.atomic()` for cart mutations, stock decrements, order snapshots, and payment records (`COD`, `UPI`, `CARD`).
- **Pricing, Offers & Coupons:** One zero-query quote calculator (`compute_order_quote` in `apps/orders/selectors.py`) drives previews, cart mutations, signed checkout digests, and locked order creation. Supports MRP vs. selling price comparison, global/genre/book-scoped `Offer`s, and `PUBLIC` / `UNLISTED` / `TARGETED` `Coupon`s supporting `ALL_USERS`, `SPECIFIC_USERS`, `NEW_CUSTOMERS`, and `REPEAT_READERS` segments, plus free-delivery threshold progress (`₹499.00` net merchandise after coupons, `₹49.00` delivery below threshold).
- **Order confirmation.** Checkout uses a signed 30-minute summary of the customer, books, quantities, unit prices, offers, coupon, discount, delivery and total. Changed terms require another confirmation. A first-order promotion excludes customers with non-cancelled orders. Repeat Readers need two delivered orders with simulated payment.
- **Orders & Invoices:** Order history is paginated at `12` orders per page with at most `3` snapshot preview lines per card. Detail views and printable invoices retain all checkout-time lines. Orders advance from `PLACED` → `PROCESSING` → `SHIPPED` → `DELIVERED`. Customers can cancel a placed order. Operators may also cancel during processing. Cancellation restores stock and releases coupon usage once.

### 5. Custom Admin Operations Portal & Notifications (`apps/dashboard`)
- **Operations Overview:** Revenue KPIs, order status breakdown, top-selling & top-rated book tables, low/out-of-stock watchlist, and streaming chunked CSV report export (`/manage/reports/export/`).
- **Full Management Consoles:** CRUD & inline management for Books (with stock controls and normalized JPEG, PNG and WebP uploads), Genres, Authors, independently paginated Offers & Coupons (with rate-limited user-search targeting instead of unbounded `<select>` dumps), Order Status transitions, and User roles/accounts.
- **In-App Notifications & Theme System:** Notification bell for order updates and low/out-of-stock alerts, zero-flicker light/dark theme switching synchronized via `<meta name="color-scheme">` and `light-dark()` (`static/js/theme-init.js`), self-hosted variable WOFF2 fonts (`static/fonts/`), PWA manifest & PNG icons, and accessible `350px+` mobile-first layouts with `44px` touch targets.

---

## Architecture & Engineering Standards

Every Django app inside `apps/` adheres to a strict **4-layer separation of concerns** documented in [`AGENTS.md`](AGENTS.md):

1. **`models.py`** — Database schema, `CheckConstraint`s, `UniqueConstraint`s, `PROTECT`/`CASCADE` rules, and derived `@property` helpers.
2. **`services.py`** — State-changing business logic wrapped in `transaction.atomic()` with explicit `ValidationError` / domain exceptions.
3. **`selectors.py`** — Read-only queries and aggregations optimized with `select_related()`, `prefetch_related()`, `annotate()`, and `aggregate()`.
4. **`views.py`** — Thin controllers (`<25` lines per view) validating inputs, calling selectors/services, and returning responses.

Additional repository conventions:
- **Security & Modern Web Hardening:** Django `6.1` native nonce-based **Content Security Policy** (`ContentSecurityPolicyMiddleware` + `POST /core/csp-report/` + Trusted Types Report-Only by default, configurable via `DJANGO_TRUSTED_TYPES_ENFORCE`), `Permissions-Policy`, `Cross-Origin-Resource-Policy: same-origin`, `FetchMetadataMiddleware` (`Sec-Fetch-*`), `HttpOnly` CSRF via `<meta name="csrf-token">`, `Clear-Site-Data` on logout, cache-backed rate limiting (`apps/core/ratelimit.py`), `ManifestStaticFilesStorage` hashed assets in production (`immutable` cache for hashed paths, `no-cache` revalidation for unhashed paths), bfcache-friendly caching on public catalogue routes, inline SVG sprites (`#icon-star`, `#icon-bookmark`), and an inert `application/json` book metadata block (`#book-jsonld`, emitted by Django's `json_script` helper rather than `application/ld+json`).
- **Validation SSOT:** All regex patterns and field validators live in `apps/core/validators.py`; shared promotion field/domain validators live in `apps/orders/validators.py`.
- **Styling SSOT:** All color tokens (`light-dark()` and semantic contrast tokens), self-hosted `@font-face` rules, fluid typography (`clamp()`), spacing, and motion variables (`sibling-index()`, scroll-driven progress bar, native `@view-transition`) live in `static/css/tokens.css` and `static/css/motion.css` (no raw hex/rgb/hsl in feature CSS; no inline styles/scripts in HTML templates). Checkout/payment styles live in `static/css/checkout.css` (loaded only on `/orders/checkout/`).
- **Frontend JS:** Centralized `data-action` event delegation, shared `apiFetch()`, CSRF meta lookup, and safe scroll-reveal in `static/js/core.js`; isolated `DOMParser` fragment parsing boundary in `static/js/partials.js`; cart controls in `static/js/orders.js`; checkout/simulated-payment modal in `static/js/checkout.js` (loaded only on `/orders/checkout/`); promotion targeting search in `static/js/promotions.js` (loaded only on promotion forms). Trusted Types stays in **report-only mode** until a real Chromium pass validates zero violations with an audited sanitizer policy (no pass-through or global default policy is shipped).

---

## Repository Structure

```text
online-books-system/
├── apps/
│   ├── accounts/          # Custom User, UserAddress, auth, profile management
│   ├── catalogue/         # Genres, Authors, Books, Reviews, SVG covers & management commands
│   ├── core/              # SSOT validators, security/CSP/bfcache middleware, rate limiting, state API
│   ├── dashboard/         # Admin Operations Portal, CSV exports, Notification bell
│   ├── orders/            # Cart, Offers, Coupons, Checkout, Orders, Payments, Invoices
│   └── reading/           # Wishlist, ReadingList, annual reading goal analytics
├── config/                # Django settings, root URLs, WSGI/ASGI entrypoints
├── demo_data/             # Committed offline JSON fixtures (genres, authors, books, activity)
├── scripts/
│   ├── install_gcp.sh     # Full Ubuntu/Debian GCP VM installer (PostgreSQL, Gunicorn, Nginx, SSL)
│   └── load_gcp_demo.sh   # Local demo only, refuses privileged execution
├── static/
│   ├── css/               # Design tokens, base layout, components, motion, orders, checkout, app styles
│   ├── fonts/             # Self-hosted Fraunces & Plus Jakarta Sans variable WOFF2 fonts
│   ├── images/covers/     # 60 local book cover sets (JPG, WebP & AVIF; zero external runtime calls)
│   ├── js/                # theme-init, partials, core, catalogue, reading, orders, checkout, promotions
│   └── manifest.webmanifest # PWA web app manifest
├── templates/             # Base layout, reusable component partials, feature templates
├── tests/browser/         # Test-only Playwright + axe-core smoke & Trusted Types harness
├── .env.example           # Environment variable template
├── AGENTS.md              # Engineering & design Single Source of Truth
├── LICENSE                # MIT License
├── manage.py
├── requirements.in       # Direct dependency pins
└── requirements.txt      # Hash-locked installation set
```

---

## Quick Start (Local Development)

### Prerequisites
- Python **3.12–3.14**
- `git`
- Optional: **PostgreSQL 15+** (automatically uses local `db.sqlite3` fallback when `DATABASE_URL` is unset)

### Installation

```bash
# 1. Clone the repository
git clone https://github.com/aryan-tid/online-books-system.git
cd online-books-system

# 2. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install Python dependencies
python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
python -m pip check

# 4. Select the local demo environment on first install. Keep any existing .env.
test -e .env || cp .env.example .env

# 5. Apply migrations and load the reproducible 70-book offline demo dataset
python manage.py migrate
python manage.py load_demo_data

# 6. Start the development server
python manage.py runserver
```

Visit `http://127.0.0.1:8000/`. For an existing local setup, explicitly set `DJANGO_ENV=demo` and `DJANGO_DEBUG=True` to use fixtures. The demo commands can replace accounts and activity. Use an isolated database. For normal development use `DJANGO_ENV=development` and skip fixture loading. Never copy local settings or demo credentials to a public service.

> **Minimal test seed:** The lightweight 24-book fixture command `python manage.py seed_books` is also preserved for quick unit testing.

---

## Demo Accounts & Promo Codes

After running `python manage.py load_demo_data`, the following accounts and promotions are ready immediately:

| Role | Email | Username | Password |
| :--- | :--- | :--- | :--- |
| **Admin** | `admin@booksystem.local` | `admin` | `Admin@12345` |
| **Primary Reader** | `reader@booksystem.local` | `reader` | `Reader@12345` |
| **Additional Readers** | `priya.sharma@example.in`, `rohan.iyer@example.in`, etc. | *(see `demo_data/users_and_activity.json`)* | `Reader@12345` |

### Included Demo Dataset Scope
- **10** genres, **34** real authors, **70** real books (`55` local JPG/WebP/AVIF covers + `15` crisp 2:3 SVG fallbacks), **11** users, **243** book reviews, **135** reading list entries, **41** wishlists, **22** orders across all lifecycle states, **5** active offers, **6** coupons (`WELCOME15`, `BOOKFEST100`, `NEWREADER10`, `SECRET50`, `VIPREADER20`, `LOYALREADER12`), and **17** notifications.

---

## Production Deployment on Google Cloud Platform (GCP VM)

### Before deploying

Use a dedicated Ubuntu or Debian VM with systemd, Python 3.12–3.14 and a public DNS name pointing to the VM. Permit inbound TCP 80 for ACME and redirects, 443 for HTTPS and restricted administrative access. Keep the database, Redis and Gunicorn private. Verify DNS, firewall rules and time synchronization before installation.

For an upgrade, stop writes and back up PostgreSQL, uploaded media and the protected environment file to encrypted off-host storage. Test restoration in isolation. The installer requires database and application object ownership by `obs_migrate`. It stops on legacy database ownership. Rehearse ownership transfer and copy legacy media before switching over. Remove all old demo accounts and rotate exposed secrets. Disabling imports leaves existing records untouched.

The account migration chooses the newest saved address for any user who has addresses but no default, then synchronizes the profile address. Existing email addresses start unconfirmed.

The forward-only `orders.0004_reconcile_orders` migration takes legacy customer, catalogue and coupon descriptions from the values still available. Original values that changed before migration cannot be recovered automatically. Investigate amount mismatches, excess coupon use, invalid reading states, duplicate default addresses, out-of-range prices and quantities before retrying migrations. Rollback requires restoring a matching backup and release. New orders accept up to 100,000 copies per line, a maximum book price of ₹999,999.99 and totals below ₹100,000,000,000,000.00.

### Installation and administrator enrollment

```bash
sudo bash scripts/install_gcp.sh --domain books.example.com --admin-email owner@example.com
```

Enter a unique password of at least 12 characters at the private prompt for initial setup. An active superuser is left unchanged on reruns. For unattended installation pass `--yes` and inject `OBS_ADMIN_PASSWORD` through the deployment environment. Optional flags include `--email` for Certbot, `--admin-username`, `--admin-first-name` and `--admin-last-name`. There is no HTTP fallback or production demo import.

Before signing in, enroll the operator on a private, unrecorded terminal. Replace the final `admin` with the actual username. Enter the displayed key in a time-based authenticator, confirm the code and wait for the next code to sign in. Keep the key private. For verified device recovery, repeat with `--replace`.

```bash
sudo systemd-run --pty --wait --collect --uid=obs_migrate \
  -p EnvironmentFile=/etc/leaf-spine.env -p WorkingDirectory=/opt/leaf-spine/current \
  /opt/leaf-spine/current/.venv/bin/python manage.py enroll_admin admin
```

Production portal sessions expire after an hour. The portal requires an active ADMIN or superuser and a verified authenticator. The conventional Django admin URL is disabled. Grant only the needed Django permissions through trusted operator tooling using the migration identity. Available permissions are `dashboard.manage_accounts`, `dashboard.manage_stock`, `dashboard.manage_catalogue`, `dashboard.manage_orders`, `dashboard.manage_promotions` and `dashboard.export_reports`. Creating a book requires both catalogue and stock permissions. Staff status alone does not confer access.

### Configuration and operations

- The default environment is production. Set a random `DJANGO_SECRET_KEY`, one public `DJANGO_ALLOWED_HOSTS` name, its HTTPS origin in `DJANGO_CSRF_TRUSTED_ORIGINS`, PostgreSQL `DATABASE_URL` and a dedicated Redis `CACHE_URL`. Leave debug off. HTTPS redirects, secure cookies and CSP enforcement are required. Set `DJANGO_TRUSTED_PROXY_COUNT=1` only behind the provided private Nginx proxy or equivalent header rewriting.
- The installer writes root-only `/etc/leaf-spine.env`, releases under `/opt/leaf-spine` and media under `/var/lib/leaf-spine/media`. PostgreSQL uses peer authentication with separate migration and runtime roles. Redis uses a dedicated Unix socket. Daily `leaf-purge.timer` runs `purge_submissions` to remove expired signed-form receipts. On other platforms schedule this command daily.
- HSTS starts at 300 seconds. Increase `DJANGO_SECURE_HSTS_SECONDS` after confirming reliable HTTPS. Enable `DJANGO_HSTS_INCLUDE_SUBDOMAINS=True` only after checking all subdomains. `DJANGO_HSTS_PRELOAD=True` also requires at least 31536000 seconds. Checks W005 and W021 are silenced only while the respective option is disabled. Restart the service after changes.
- Check certificate renewal, HTTPS status, cache health, disk space, service errors, repeated throttling and backup restoration before opening access. Compare restored order counts, payment counts, payment amounts and order totals against the source.

```bash
sudo systemctl status online-books-system leaf-cache leaf-purge.timer
sudo journalctl -u online-books-system -n 100
sudo nginx -t
sudo certbot renew --dry-run
```

---

### Account email delivery

Development and demo environments print email to the local console. Keep the console private because links grant access to account actions. Tests use an in-memory mailbox.

For production, set `EMAIL_HOST`, `EMAIL_PORT` (default `587`), `DEFAULT_FROM_EMAIL` and any required `EMAIL_HOST_USER` and `EMAIL_HOST_PASSWORD` credentials. The relay must support STARTTLS. The GCP service reads these settings from the optional root-owned, mode `0600` file `/etc/leaf-spine-mail.env`. Restart `online-books-system.service` after changing it. Without a host and sender the site displays an unavailable message for email changes and password recovery. Confirm delivery to a controlled mailbox before inviting users. Exclude tokens and login return URLs from proxy logs.

## Refreshing Demo Fixtures (Optional, Developer Use)

To regenerate `demo_data/*.json` and re-download/validate cover images from the public Open Library API:

```bash
python manage.py fetch_and_build_demo_data
```

To rebuild fixtures offline using local enrichment and SVG cover fallbacks:

```bash
python manage.py fetch_and_build_demo_data --skip-network
```

To regenerate WebP/AVIF derivatives for local book covers (e.g., after adding new `.jpg` covers):

```bash
python manage.py optimize_covers
```

---

## Verification & Testing

Run these with local configuration. Repeat on an isolated PostgreSQL database with permission to create test databases. SQLite skips the six concurrent row-lock tests. The suite uses an isolated in-memory cache. Verify the shared Redis instance independently during deployment.

```bash
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py check
.venv/bin/python manage.py test --noinput
for file in static/js/*.js; do node --check "$file" || exit 1; done
```

Key Phase 3 suites included in `manage.py test`:
- `apps.core.test_architecture` — AST checks for duplicate service definitions, `<25`-line views (including decorators), direct ORM calls in views, raw CSS colors outside `tokens.css`, inline styles/scripts/event handlers, plus rendered duplicate-ID and broken-label checks.
- `apps.core.test_performance` — route SQL budgets, 70→700 concentrated growth checks across shelves/genres/authors/overview, 40-order pagination check, 1,200-row streaming CSV memory bound, and 40-offer pricing query budget.
- `apps.core.test_phase3` — zero-query `compute_order_quote` parity, delivery thresholds (`₹498.99` / `₹499.00` / `₹499.01`), SQL recommendation ranking parity, scoped `/core/state/?book_ids=...`, admin promo pagination & user search permissions, `ManifestStaticFilesStorage` cover hashing, and `DJANGO_TRUSTED_TYPES_ENFORCE` CSP toggle.

Test-only browser harness (excluded from `requirements.txt`):

```bash
npm --prefix tests/browser install --no-audit --no-fund
npx --prefix tests/browser playwright install --with-deps chromium
OBS_BASE_URL=http://127.0.0.1:8000 npm --prefix tests/browser run test:smoke
OBS_BASE_URL=http://127.0.0.1:8000 npm --prefix tests/browser run test:trusted-types
```

For dependency updates, review direct pins in `requirements.in`, regenerate hashes with `uv pip compile --universal --python-version 3.12 --generate-hashes --no-header requirements.in -o requirements.txt`, and test a clean installation. CI runs SQLite (including deploy check and `collectstatic`), PostgreSQL 18, JS syntax checks, `shellcheck`, and the Playwright smoke suite.

### Current Unverified Gates
- PostgreSQL 18 runtime query plans and concurrent row-lock tests require a PostgreSQL service (configured in CI).
- Live Chromium Playwright/axe-core execution, Trusted Types enforcement traces, and font preload LCP/CLS comparisons require a browser runner.
- Physical screen-reader testing, live SMTP delivery, and GCP VM deployment rehearsal (Nginx headers, Certbot, Redis Unix socket, backup/restore) require staging infrastructure.

---

## Credits, Tools & Third-Party Licenses

This project is built using the following open-source tools, libraries, fonts, and public data sources:

| Tool / Resource | Purpose | License |
| :--- | :--- | :--- |
| **[Python](https://www.python.org/)** | Core backend language (3.12+) | Python Software Foundation License (PSFL) |
| **[Django](https://www.djangoproject.com/)** | Web framework, ORM, auth, templates, migrations | BSD-3-Clause License |
| **[PostgreSQL](https://www.postgresql.org/)** | Production relational database | PostgreSQL License |
| **[psycopg](https://www.psycopg.org/)** | PostgreSQL database adapter for Python | LGPL-3.0 License |
| **[dj-database-url](https://github.com/jazzband/dj-database-url)** | `DATABASE_URL` configuration parser | BSD-3-Clause License |
| **[python-dotenv](https://github.com/theskumar/python-dotenv)** | `.env` configuration loader | BSD-3-Clause License |
| **[Pillow](https://python-pillow.org/)** | Cover image verification & upload validation | MIT-CMU / HPND License |
| **[Gunicorn](https://gunicorn.org/)** | Production Python WSGI HTTP server | MIT License |
| **[Nginx](https://nginx.org/)** | Reverse proxy & static/media file server | 2-Clause BSD License |
| **[Certbot / Let's Encrypt](https://certbot.eff.org/)** | Automated TLS/SSL certificates | Apache-2.0 License |
| **[systemd](https://systemd.io/)** | Linux service supervisor | LGPL-2.1-or-later |
| **[Open Library API](https://openlibrary.org/developers/api)** *(Internet Archive)* | Public bibliographic metadata & cover images pre-fetched into offline fixtures | Open Data / Internet Archive Terms |
| **[Fraunces](https://fonts.google.com/specimen/Fraunces)** *(Undercase Type)* | Self-hosted editorial display serif variable font (`static/fonts/`) | SIL Open Font License 1.1 |
| **[Plus Jakarta Sans](https://fonts.google.com/specimen/Plus+Jakarta+Sans)** *(Tokotype)* | Self-hosted geometric UI sans-serif variable font (`static/fonts/`) | SIL Open Font License 1.1 |

---

## License

This project is licensed under the **MIT License** — see the [`LICENSE`](LICENSE) file for details.
