"""Django settings for the Online Books System."""

import re
import os
import sys
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

_RUNNING_TESTS = sys.argv[1:2] == ["test"]
DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() in {"1", "true", "yes", "on"}
ENVIRONMENT = os.getenv("DJANGO_ENV", "production")
if ENVIRONMENT not in {"production", "development", "demo"}:
    raise ImproperlyConfigured("DJANGO_ENV must be production, development or demo.")
DEVELOPMENT = ENVIRONMENT != "production" or _RUNNING_TESTS
if DEBUG and not DEVELOPMENT:
    raise ImproperlyConfigured("Production cannot enable DJANGO_DEBUG.")
ALLOW_DEMO_DATA = _RUNNING_TESTS or (DEBUG and ENVIRONMENT == "demo")
REQUIRE_ADMIN_OTP = not DEVELOPMENT
OTP_TOTP_ISSUER = "Leaf & Spine"
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "").strip()
ALLOWED_HOSTS = [host.strip() for host in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",") if host.strip()]
CSRF_TRUSTED_ORIGINS = [
    origin.strip() for origin in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if origin.strip()
]
TRUSTED_PROXY_COUNT = int(os.getenv("DJANGO_TRUSTED_PROXY_COUNT", "0"))
USE_X_FORWARDED_HOST = False
if TRUSTED_PROXY_COUNT < 0:
    raise ImproperlyConfigured("DJANGO_TRUSTED_PROXY_COUNT must be non-negative.")
if TRUSTED_PROXY_COUNT:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

if DEVELOPMENT:
    SECRET_KEY = SECRET_KEY or "django-insecure-local-development-only"
    ALLOWED_HOSTS = ALLOWED_HOSTS or ["localhost", "127.0.0.1"]
else:
    if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 10 or SECRET_KEY.startswith(("django-insecure-", "change-me")):
        raise ImproperlyConfigured("Set a strong, randomly generated DJANGO_SECRET_KEY.")
    if len(ALLOWED_HOSTS) != 1 or not re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", ALLOWED_HOSTS[0]
    ):
        raise ImproperlyConfigured("Set DJANGO_ALLOWED_HOSTS to the public DNS name.")
    if any(origin != f"https://{ALLOWED_HOSTS[0]}" for origin in CSRF_TRUSTED_ORIGINS):
        raise ImproperlyConfigured("Only the public HTTPS origin may be trusted.")
    for flag in ("DJANGO_SECURE_SSL_REDIRECT", "DJANGO_COOKIE_SECURE", "DJANGO_CSP_ENFORCE"):
        if os.getenv(flag, "true").lower() not in {"true", "1", "yes", "on"}:
            raise ImproperlyConfigured(f"{flag} is required in production.")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_otp",
    "django_otp.plugins.otp_totp",
    # Domain apps
    "apps.core",
    "apps.accounts",
    "apps.catalogue",
    "apps.reading",
    "apps.orders",
    "apps.dashboard",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "apps.core.middleware.FetchMetadataMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "apps.core.middleware.NoStoreDynamicPagesMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.csp",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.selectors.browser_identity",
                "apps.orders.context_processors.cart_badge",
                "apps.dashboard.context_processors.notification_bell",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# PostgreSQL via DATABASE_URL, with local SQLite fallback ONLY when DATABASE_URL is unset
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if not DEVELOPMENT and not DATABASE_URL.startswith(("postgresql://", "postgres://")):
    raise ImproperlyConfigured("Production requires a PostgreSQL DATABASE_URL.")
if DATABASE_URL:
    DATABASES = {
        "default": dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=600,
            conn_health_checks=True,
        )
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

CACHE_URL = os.getenv("CACHE_URL", "").strip()
if _RUNNING_TESTS:
    CACHE_URL = ""  # Test cache.clear() must never flush a shared instance.
if CACHE_URL.startswith(("redis://", "rediss://", "unix://")):
    CACHES = {"default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": CACHE_URL,
        "KEY_PREFIX": "leaf",
        "OPTIONS": {"socket_connect_timeout": 2, "socket_timeout": 2},
    }}
elif DEVELOPMENT and not CACHE_URL:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
else:
    raise ImproperlyConfigured("Set CACHE_URL to a dedicated Redis instance.")

AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "catalogue:home"
LOGOUT_REDIRECT_URL = "catalogue:home"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = os.getenv("STATIC_URL", "/static/")
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

if not DEBUG and not _RUNNING_TESTS:
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"
        },
    }

MEDIA_URL = os.getenv("MEDIA_URL", "/media/")
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", BASE_DIR / "media"))

# Security, Cookie & Content Security Policy Hardening
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
# CSRF token is read from <meta name="csrf-token"> in static/js/core.js so cookie stays HttpOnly.
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
PERMISSIONS_POLICY = "camera=(), geolocation=(), microphone=(), payment=(), usb=()"

_CSP_ENFORCE = os.getenv("DJANGO_CSP_ENFORCE", "True" if not DEBUG else "False").lower() in {
    "1",
    "true",
    "yes",
    "on",
}

_BASE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.NONCE, CSP.STRICT_DYNAMIC, CSP.REPORT_SAMPLE],
    "style-src": [CSP.SELF],
    "font-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:"],
    "connect-src": [CSP.SELF],
    "manifest-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
    "report-to": "csp-endpoint",
}

_TRUSTED_TYPES_CSP = {
    **_BASE_CSP,
    "require-trusted-types-for": ["'script'"],
    "trusted-types": ["obs-html"],
}

_TRUSTED_TYPES_ENFORCE = os.getenv("DJANGO_TRUSTED_TYPES_ENFORCE", "false").lower() in {
    "1",
    "true",
    "yes",
    "on",
}

if _CSP_ENFORCE:
    SECURE_CSP = _TRUSTED_TYPES_CSP if _TRUSTED_TYPES_ENFORCE else _BASE_CSP
    SECURE_CSP_REPORT_ONLY = {} if _TRUSTED_TYPES_ENFORCE else _TRUSTED_TYPES_CSP
else:
    SECURE_CSP = {
        "object-src": [CSP.NONE],
        "base-uri": [CSP.NONE],
        "frame-ancestors": [CSP.NONE],
    }
    SECURE_CSP_REPORT_ONLY = _TRUSTED_TYPES_CSP

if not DEVELOPMENT:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_NAME = "__Host-sessionid"
    CSRF_COOKIE_NAME = "__Host-csrftoken"
    SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_SECURE_HSTS_SECONDS", "300"))
    if SECURE_HSTS_SECONDS < 1:
        raise ImproperlyConfigured("Production requires a positive HSTS lifetime.")
    SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv("DJANGO_HSTS_INCLUDE_SUBDOMAINS", "false").lower() == "true"
    SECURE_HSTS_PRELOAD = os.getenv("DJANGO_HSTS_PRELOAD", "false").lower() == "true"
    if SECURE_HSTS_PRELOAD and (not SECURE_HSTS_INCLUDE_SUBDOMAINS or SECURE_HSTS_SECONDS < 31536000):
        raise ImproperlyConfigured("HSTS preload requires one year and all subdomains.")
    # These two opt-in policies are deliberately staged. Keep all other deployment checks fatal.
    SILENCED_SYSTEM_CHECKS = [
        code for code, enabled in (("security.W005", SECURE_HSTS_INCLUDE_SUBDOMAINS),
                                   ("security.W021", SECURE_HSTS_PRELOAD)) if not enabled
    ]

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
    },
    "loggers": {
        "obs.security": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Transactional email stays local during development. Production uses an operator's SMTP relay.
PASSWORD_RESET_TIMEOUT = 3600
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 8
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "bookshop@localhost" if DEVELOPMENT else "")
MAIL_AVAILABLE = DEVELOPMENT or bool(EMAIL_HOST and DEFAULT_FROM_EMAIL)
EMAIL_BACKEND = (
    "django.core.mail.backends.console.EmailBackend" if DEVELOPMENT else "django.core.mail.backends.smtp.EmailBackend"
)

CSRF_FAILURE_VIEW = "apps.core.views.csrf_failure"
