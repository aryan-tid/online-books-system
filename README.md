<p align="center">
  <img src="static/images/logo.svg" alt="Leaf &amp; Spine Logo" width="64" height="64">
</p>

# Leaf & Spine — Online Books System

A full-stack editorial online bookstore, personal reading tracker, promotions engine, and custom admin operations portal built with **Python 3.12+**, **Django**, **PostgreSQL**, **HTML5**, **Vanilla CSS3**, and **Vanilla ES6+**.

Designed around a tactile independent-bookshop aesthetic (*Crisp Alabaster & Botanical Emerald* in light mode, *Obsidian & Emerald* in dark mode), the application includes a fully offline, reproducible 70-book demo dataset with locally cached cover images and one-command deployment scripts for Google Cloud Platform (GCP) VMs.

---

## Key Features

### 1. Storefront & Book Catalogue (`apps/catalogue`)
- **Curated Storefront:** Editorial hero, featured books, genre highlights, active storefront promo strip, and personalized recommendations.
- **Search & Discovery:** Full-text filtering across title, author, ISBN-13, and description; live search suggestions (`/books/suggest/`); multi-criteria filtering by genre, author, price range, and in-stock status; sorting (`newest`, `price_asc`, `price_desc`, `rating`).
- **Directories & Detail Views:** Dedicated genre and author directory pages, book detail pages with rating breakdown bars, verified customer reviews (`1–5` stars), related titles, and instant cart/wishlist/shelf controls.
- **Offline Cover Pipeline:** Book covers stored locally under `static/images/covers/` with generated **AVIF & WebP** `<picture>` derivatives (`optimize_covers`), LCP `fetchpriority="high"` / lazy loading, and an automatic deterministic 2:3 SVG cover fallback (`apps/catalogue/covers.py`).

### 2. Customer Accounts & Address Book (`apps/accounts`)
- **Authentication & Profiles:** Custom `User` model (`CUSTOMER` / `ADMIN` roles), registration, login/logout, favorite genre selection, and annual reading goal targets (`1–365` books).
- **Multi-Address Book:** Multiple saved delivery addresses (`Home`, `Office`, `Hostel`, etc.) with Indian mobile (`+91` / 10-digit) and 6-digit PIN validation, optimistic concurrency checks, and default-address synchronization.

### 3. Personal Reading Library & Wishlist (`apps/reading`)
- **My Library Dashboard:** Tabbed shelf manager (`Overview`, `Reading`, `Want to Read`, `Completed`, `Wishlist`).
- **Goal & Analytics Tracking:** Annual reading goal progress bar, total pages read, completed-this-year counter, and genre breakdown charts.
- **AJAX Toggles:** Instant wishlist and reading-status updates (`WANT_TO_READ`, `READING`, `COMPLETED`) with real-time goal recalculation.

### 4. Cart, Promotions, Checkout & Orders (`apps/orders`)
- **Persistent Cart & Atomic Checkout:** Row-level database locking (`select_for_update()`) inside `transaction.atomic()` for cart mutations, stock decrements, order snapshots, and payment records (`COD`, `UPI`, `CARD`).
- **Pricing, Offers & Coupons:** MRP vs. selling price comparison, global/genre/book-scoped `Offer`s, and `PUBLIC` / `UNLISTED` / `TARGETED` `Coupon`s supporting `ALL_USERS`, `SPECIFIC_USERS`, `NEW_CUSTOMERS`, and `REPEAT_READERS` segments, plus free-delivery threshold progress (`₹499.00`).
- **Orders & Invoices:** Order lifecycle tracking (`PLACED` → `PROCESSING` → `SHIPPED` → `DELIVERED` / `CANCELLED`), stock-restoring cancellation for placed orders, and printable invoices.

### 5. Custom Admin Operations Portal & Notifications (`apps/dashboard`)
- **Operations Overview:** Revenue KPIs, order status breakdown, top-selling & top-rated book tables, low/out-of-stock watchlist, and CSV report export (`/manage/reports/export/`).
- **Full Management Consoles:** CRUD & inline management for Books (with stock controls and cover URL/upload validation), Genres, Authors, Offers & Coupons, Order Status transitions, and User roles/accounts.
- **In-App Notifications & Theme System:** Notification bell for order updates and low/out-of-stock alerts, zero-flicker light/dark theme switching synchronized via `<meta name="color-scheme">` and `light-dark()` (`static/js/theme-init.js`), self-hosted variable WOFF2 fonts (`static/fonts/`), PWA manifest & PNG icons, and accessible `350px+` mobile-first layouts with `44px` touch targets.

---

## Architecture & Engineering Standards

Every Django app inside `apps/` adheres to a strict **4-layer separation of concerns** documented in [`AGENTS.md`](AGENTS.md):

1. **`models.py`** — Database schema, `CheckConstraint`s, `UniqueConstraint`s, `PROTECT`/`CASCADE` rules, and derived `@property` helpers.
2. **`services.py`** — State-changing business logic wrapped in `transaction.atomic()` with explicit `ValidationError` / domain exceptions.
3. **`selectors.py`** — Read-only queries and aggregations optimized with `select_related()`, `prefetch_related()`, `annotate()`, and `aggregate()`.
4. **`views.py`** — Thin controllers (`<25` lines per view) validating inputs, calling selectors/services, and returning responses.

Additional repository conventions:
- **Security & Modern Web Hardening:** Django `6.1` native nonce-based **Content Security Policy** (`ContentSecurityPolicyMiddleware` + `POST /core/csp-report/` + Trusted Types Report-Only), `Permissions-Policy`, `Cross-Origin-Resource-Policy: same-origin`, `FetchMetadataMiddleware` (`Sec-Fetch-*`), `HttpOnly` CSRF via `<meta name="csrf-token">`, `Clear-Site-Data` on logout, cache-backed rate limiting (`apps/core/ratelimit.py`), `ManifestStaticFilesStorage` hashed assets in production, bfcache-friendly caching on public catalogue routes, inline SVG sprites (`#icon-star`, `#icon-bookmark`), and JSON-LD `Book` metadata.
- **Validation SSOT:** All regex patterns and field validators live in `apps/core/validators.py`.
- **Styling SSOT:** All color tokens (`light-dark()` + AA-verified contrast), self-hosted `@font-face` rules, fluid typography (`clamp()`), spacing, and motion variables (`sibling-index()`, scroll-driven progress bar, native `@view-transition`) live in `static/css/tokens.css` and `static/css/motion.css` (no raw hex/rgb/hsl in feature CSS; no inline styles/scripts in HTML templates).
- **Frontend JS:** Centralized `data-action` event delegation, shared `apiFetch()`, CSRF meta lookup, Trusted-Types-ready `DOMParser` partial swaps, and safe scroll-reveal in `static/js/core.js`.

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
│   └── load_gcp_demo.sh   # Idempotent migrate + collectstatic + load_demo_data helper
├── static/
│   ├── css/               # Design tokens, base layout, components, motion, app styles
│   ├── fonts/             # Self-hosted Fraunces & Plus Jakarta Sans variable WOFF2 fonts
│   ├── images/covers/     # 60 local book cover sets (JPG, WebP & AVIF; zero external runtime calls)
│   ├── js/                # Theme init, core delegation/CSRF, app-specific scripts
│   └── manifest.webmanifest # PWA web app manifest
├── templates/             # Base layout, reusable component partials, feature templates
├── .env.example           # Environment variable template
├── AGENTS.md              # Engineering & design Single Source of Truth
├── LICENSE                # MIT License
├── manage.py
└── requirements.txt
```

---

## Quick Start (Local Development)

### Prerequisites
- Python **3.12+** (tested on Python 3.14)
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
pip install --upgrade pip
pip install -r requirements.txt

# 4. Configure environment variables (optional for SQLite dev)
cp .env.example .env

# 5. Apply migrations and load the reproducible 70-book offline demo dataset
python manage.py migrate
python manage.py load_demo_data

# 6. Start the development server
python manage.py runserver
```

Visit `http://127.0.0.1:8000/`.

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

### Prerequisites on GCP
1. Create an **Ubuntu 22.04 / 24.04 LTS** or **Debian 12** Compute Engine VM.
2. In your GCP VPC Firewall rules, allow **HTTP (port 80)** and **HTTPS (port 443)** traffic.
3. If hosting on a custom domain, point your domain's DNS **A record** to the VM's external IP address.

### One-Command Automated Installation

Clone the repository onto the VM and run [`scripts/install_gcp.sh`](scripts/install_gcp.sh) with `sudo`:

```bash
git clone https://github.com/aryan-tid/online-books-system.git
cd online-books-system
sudo bash scripts/install_gcp.sh
```

The installer interactively prompts you for:
1. **Domain name or VM public IP** (e.g., `books.example.com`).
2. **Store Administrator details & password** (email, username, first/last name, and password — saved directly as the live admin account instead of any default demo admin password).
3. **Free HTTPS via Let's Encrypt Certbot** (automatically configures SSL & HTTP→HTTPS redirect if DNS is pointed).
4. **Demo dataset loading** (loads `demo_data/*.json` into PostgreSQL offline while preserving your configured admin account).

What `install_gcp.sh` sets up automatically:
- System packages (`python3`, `python3-venv`, `postgresql`, `nginx`, `certbot`, Pillow build dependencies including `libwebp-dev`).
- PostgreSQL database `online_books_system` and dedicated user `obs_user` with a strong hex-generated password.
- Python `.venv` with `requirements.txt` (including `gunicorn`).
- Production `.env` (`DJANGO_DEBUG=False`, hex `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `DJANGO_CSP_ENFORCE=True`, `DJANGO_TRUSTED_PROXY_COUNT=1`, initial `DJANGO_SECURE_HSTS_SECONDS=300` rollout, `DATABASE_URL`) — safely preserving existing secret/HSTS/SSL settings on re-run.
- `systemd` service `/etc/systemd/system/online-books-system.service` running Gunicorn on `127.0.0.1:8000` (auto-started on boot).
- Nginx reverse proxy `/etc/nginx/sites-available/online-books-system` with `gzip`, modern MIME types (`image/avif`, `application/manifest+json`), edge security headers, `/media/` sandbox CSP, `immutable` caching **only** on content-hashed `ManifestStaticFilesStorage` assets, and `must-revalidate` caching on unhashed `/static/` files.
- Re-run safe Certbot HTTPS setup (`--reinstall` if a cert already exists) followed by `manage.py check --deploy`.

#### Non-Interactive Flags

```bash
OBS_ADMIN_PASSWORD="StrongPassword123!" sudo --preserve-env=OBS_ADMIN_PASSWORD \
  bash scripts/install_gcp.sh \
  --domain books.example.com \
  --admin-email admin@books.example.com \
  --admin-username admin \
  --admin-first-name Aryan \
  --email you@example.com \
  --yes
```

Available flags: `--domain <host>`, `--email <email>`, `--admin-email <email>`, `--admin-username <name>`, `--admin-first-name <name>`, `--admin-last-name <name>`, `--skip-ssl`, `--skip-demo`, `-y/--yes`.

#### Useful GCP Operations Commands

```bash
# Check application service status and live logs
sudo systemctl status online-books-system
sudo journalctl -u online-books-system -f

# Re-run migrations, collectstatic, and idempotent demo data load
bash scripts/load_gcp_demo.sh
```

---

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

Run Django's migration check, system check, and test suite (89 tests):

```bash
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py check
.venv/bin/python manage.py test
```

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
