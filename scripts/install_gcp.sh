#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Online Books System — GCP VM Automated Installer (Ubuntu / Debian)
# Installs system dependencies, configures PostgreSQL, Python .venv, Gunicorn
# systemd service, Nginx reverse proxy for a chosen domain, optional HTTPS
# via Let's Encrypt Certbot, and loads the reproducible demo dataset.
# ==============================================================================

SERVICE_NAME="online-books-system"
DB_NAME="online_books_system"
DB_USER="obs_user"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

DOMAIN=""
SSL_EMAIL=""
SKIP_SSL="false"
SKIP_DEMO="false"
AUTO_YES="false"
ADMIN_EMAIL=""
ADMIN_USERNAME=""
ADMIN_FIRST_NAME=""
ADMIN_LAST_NAME=""
ADMIN_PASSWORD="${OBS_ADMIN_PASSWORD:-}"

usage() {
  cat <<EOF
Usage: sudo bash scripts/install_gcp.sh [OPTIONS]

Options:
  --domain <host>            Domain name or public IP to host on (prompted if omitted)
  --email <email>            Email address for Let's Encrypt SSL alerts (optional)
  --admin-email <email>      Administrator account email (prompted if omitted)
  --admin-username <name>    Administrator username (3-30 lowercase chars/digits/_)
  --admin-first-name <name>  Administrator first name (prompted if omitted)
  --admin-last-name <name>   Administrator last name (optional)
  --skip-ssl                 Skip automatic Certbot HTTPS setup (serve HTTP only)
  --skip-demo                Skip loading demo_data/*.json after migrations
  -y, --yes                  Accept default prompts non-interactively
  -h, --help                 Show this help message

Environment:
  OBS_ADMIN_PASSWORD         Optional admin password for non-interactive runs
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain)
      DOMAIN="${2:-}"
      shift 2
      ;;
    --email)
      SSL_EMAIL="${2:-}"
      shift 2
      ;;
    --admin-email)
      ADMIN_EMAIL="${2:-}"
      shift 2
      ;;
    --admin-username)
      ADMIN_USERNAME="${2:-}"
      shift 2
      ;;
    --admin-first-name)
      ADMIN_FIRST_NAME="${2:-}"
      shift 2
      ;;
    --admin-last-name)
      ADMIN_LAST_NAME="${2:-}"
      shift 2
      ;;
    --skip-ssl)
      SKIP_SSL="true"
      shift
      ;;
    --skip-demo)
      SKIP_DEMO="true"
      shift
      ;;
    -y|--yes)
      AUTO_YES="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage
      exit 1
      ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo "ERROR: Please run this installer with sudo or as root:" >&2
  echo "  sudo bash ${SCRIPT_DIR}/install_gcp.sh" >&2
  exit 1
fi

if ! command -v apt-get >/dev/null 2>&1; then
  echo "ERROR: This script supports Ubuntu/Debian systems with apt-get." >&2
  exit 1
fi

APP_USER="${SUDO_USER:-}"
if [[ -z "${APP_USER}" || "${APP_USER}" == "root" ]]; then
  APP_USER="$(stat -c '%U' "${REPO_ROOT}")"
fi
if [[ -z "${APP_USER}" || "${APP_USER}" == "root" ]]; then
  APP_USER="www-data"
fi
APP_GROUP="$(id -gn "${APP_USER}")"

run_as_app() {
  if [[ "${APP_USER}" == "root" ]]; then
    "$@"
  else
    sudo -u "${APP_USER}" -H "$@"
  fi
}

run_as_app_with_admin_env() {
  if [[ "${APP_USER}" == "root" ]]; then
    "$@"
  else
    sudo -u "${APP_USER}" --preserve-env=OBS_ADMIN_EMAIL,OBS_ADMIN_USERNAME,OBS_ADMIN_FIRST_NAME,OBS_ADMIN_LAST_NAME,OBS_ADMIN_PASSWORD -H "$@"
  fi
}

sanitize_domain() {
  local raw="$1"
  raw="${raw#http://}"
  raw="${raw#https://}"
  raw="${raw%%/*}"
  raw="$(echo "${raw}" | xargs)"
  echo "${raw}"
}

is_ip_or_local() {
  local host="$1"
  [[ "${host}" == "localhost" || "${host}" == "127.0.0.1" || "${host}" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]
}

# 1. Interactive Prompts
if [[ -z "${DOMAIN}" ]]; then
  echo ""
  echo "=== Leaf & Spine — GCP VM Deployment ==="
  read -r -p "Enter the domain name (or VM public IP) to host on (e.g. books.example.com): " DOMAIN
fi
DOMAIN="$(sanitize_domain "${DOMAIN}")"

if [[ -z "${DOMAIN}" || "${DOMAIN}" =~ [[:space:]] ]]; then
  echo "ERROR: A valid domain name or IP address is required." >&2
  exit 1
fi

echo ""
echo "--- Store Administrator Account Setup ---"
while [[ -z "${ADMIN_EMAIL}" || ! "${ADMIN_EMAIL}" =~ ^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$ ]]; do
  if [[ -n "${ADMIN_EMAIL}" ]]; then
    echo "Please enter a valid administrator email address." >&2
  fi
  if [[ "${AUTO_YES}" == "true" ]]; then
    echo "ERROR: --admin-email is required in non-interactive mode." >&2
    exit 1
  fi
  read -r -p "Admin email (e.g. admin@${DOMAIN}): " ADMIN_EMAIL
done
ADMIN_EMAIL="$(echo "${ADMIN_EMAIL}" | tr '[:upper:]' '[:lower:]' | xargs)"

if [[ -z "${ADMIN_USERNAME}" ]]; then
  if [[ "${AUTO_YES}" == "true" ]]; then
    ADMIN_USERNAME="admin"
  else
    read -r -p "Admin username [admin]: " ADMIN_USERNAME
    ADMIN_USERNAME="${ADMIN_USERNAME:-admin}"
  fi
fi
ADMIN_USERNAME="$(echo "${ADMIN_USERNAME}" | tr '[:upper:]' '[:lower:]' | xargs)"
while [[ ! "${ADMIN_USERNAME}" =~ ^[a-z0-9_]{3,30}$ ]]; do
  echo "Username must be 3 to 30 lowercase letters, numbers, or underscores." >&2
  if [[ "${AUTO_YES}" == "true" ]]; then
    exit 1
  fi
  read -r -p "Admin username [admin]: " ADMIN_USERNAME
  ADMIN_USERNAME="$(echo "${ADMIN_USERNAME:-admin}" | tr '[:upper:]' '[:lower:]' | xargs)"
done

while [[ -z "${ADMIN_FIRST_NAME}" || ! "${ADMIN_FIRST_NAME}" =~ ^[A-Za-z][A-Za-z\ .\-]{1,59}$ ]]; do
  if [[ -n "${ADMIN_FIRST_NAME}" ]]; then
    echo "First name must be 2-60 characters (letters, spaces, dots, or hyphens)." >&2
  fi
  if [[ "${AUTO_YES}" == "true" ]]; then
    ADMIN_FIRST_NAME="Store"
    break
  fi
  read -r -p "Admin first name: " ADMIN_FIRST_NAME
done

if [[ -z "${ADMIN_LAST_NAME}" && "${AUTO_YES}" != "true" ]]; then
  read -r -p "Admin last name (optional): " ADMIN_LAST_NAME
fi

if [[ -z "${ADMIN_PASSWORD}" ]]; then
  if [[ "${AUTO_YES}" == "true" ]]; then
    echo "ERROR: Set OBS_ADMIN_PASSWORD when using --yes." >&2
    exit 1
  fi
  while true; do
    read -r -s -p "Admin password (min 8 chars): " ADMIN_PASSWORD
    echo ""
    if [[ ${#ADMIN_PASSWORD} -lt 8 ]]; then
      echo "Password must be at least 8 characters." >&2
      continue
    fi
    read -r -s -p "Confirm admin password: " ADMIN_PASSWORD_CONFIRM
    echo ""
    if [[ "${ADMIN_PASSWORD}" != "${ADMIN_PASSWORD_CONFIRM}" ]]; then
      echo "Passwords do not match. Please try again." >&2
      continue
    fi
    unset ADMIN_PASSWORD_CONFIRM
    break
  done
elif [[ ${#ADMIN_PASSWORD} -lt 8 ]]; then
  echo "ERROR: OBS_ADMIN_PASSWORD must be at least 8 characters." >&2
  exit 1
fi

ENABLE_SSL="false"
if [[ "${SKIP_SSL}" != "true" ]] && ! is_ip_or_local "${DOMAIN}"; then
  if [[ "${AUTO_YES}" == "true" ]]; then
    ENABLE_SSL="true"
  else
    read -r -p "Enable free HTTPS via Let's Encrypt Certbot for ${DOMAIN}? [Y/n]: " ssl_reply
    ssl_reply="${ssl_reply:-Y}"
    if [[ "${ssl_reply}" =~ ^[Yy]$ ]]; then
      ENABLE_SSL="true"
      if [[ -z "${SSL_EMAIL}" ]]; then
        read -r -p "Enter email for Let's Encrypt renewal notices [${ADMIN_EMAIL}]: " SSL_EMAIL
        SSL_EMAIL="${SSL_EMAIL:-${ADMIN_EMAIL}}"
      fi
    fi
  fi
fi

LOAD_DEMO="true"
if [[ "${SKIP_DEMO}" == "true" ]]; then
  LOAD_DEMO="false"
elif [[ "${AUTO_YES}" != "true" ]]; then
  read -r -p "Load the reproducible demo bookstore dataset into PostgreSQL? [Y/n]: " demo_reply
  demo_reply="${demo_reply:-Y}"
  if [[ ! "${demo_reply}" =~ ^[Yy]$ ]]; then
    LOAD_DEMO="false"
  fi
fi

echo ""
echo "==> Configuration summary:"
echo "    Repository : ${REPO_ROOT}"
echo "    App User   : ${APP_USER}:${APP_GROUP}"
echo "    Domain     : ${DOMAIN}"
echo "    Admin      : ${ADMIN_FIRST_NAME} (${ADMIN_EMAIL} / @${ADMIN_USERNAME})"
echo "    HTTPS SSL  : ${ENABLE_SSL}"
echo "    Load Demo  : ${LOAD_DEMO}"
echo ""

# 2. System Packages
echo "==> Installing system dependencies..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
APT_PACKAGES=(
  python3
  python3-venv
  python3-pip
  python3-dev
  postgresql
  postgresql-contrib
  libpq-dev
  nginx
  build-essential
  libjpeg-dev
  libwebp-dev
  zlib1g-dev
  git
  curl
  openssl
)
if [[ "${ENABLE_SSL}" == "true" ]]; then
  APT_PACKAGES+=(certbot python3-certbot-nginx)
fi
apt-get install -y "${APT_PACKAGES[@]}"

# 3. PostgreSQL Setup
echo "==> Configuring PostgreSQL database (${DB_NAME})..."
systemctl enable --now postgresql

ENV_FILE="${REPO_ROOT}/.env"
EXISTING_SECRET=""
EXISTING_DB_PASS=""
EXISTING_HSTS=""
EXISTING_SSL_REDIRECT=""
EXISTING_COOKIE_SECURE=""
if [[ -f "${ENV_FILE}" ]]; then
  EXISTING_SECRET="$(grep -E '^DJANGO_SECRET_KEY=' "${ENV_FILE}" | head -n1 | cut -d'=' -f2- || true)"
  EXISTING_HSTS="$(grep -E '^DJANGO_SECURE_HSTS_SECONDS=' "${ENV_FILE}" | head -n1 | cut -d'=' -f2- || true)"
  EXISTING_SSL_REDIRECT="$(grep -E '^DJANGO_SECURE_SSL_REDIRECT=' "${ENV_FILE}" | head -n1 | cut -d'=' -f2- || true)"
  EXISTING_COOKIE_SECURE="$(grep -E '^DJANGO_COOKIE_SECURE=' "${ENV_FILE}" | head -n1 | cut -d'=' -f2- || true)"
  EXISTING_DB_URL="$(grep -E '^DATABASE_URL=' "${ENV_FILE}" | head -n1 | cut -d'=' -f2- || true)"
  if [[ "${EXISTING_DB_URL}" =~ ^postgresql://[^:]+:([^@]+)@ ]]; then
    EXISTING_DB_PASS="${BASH_REMATCH[1]}"
  fi
fi

# Pure hex avoids special characters that break systemd EnvironmentFile, dotenv, or sed.
DJANGO_SECRET="${EXISTING_SECRET:-$(openssl rand -hex 32)}"
DB_PASS="${EXISTING_DB_PASS:-$(openssl rand -hex 24)}"
HSTS_SECONDS="${EXISTING_HSTS:-300}"
CERT_EXISTS="false"
if [[ -f "/etc/letsencrypt/live/${DOMAIN}/fullchain.pem" ]]; then
  CERT_EXISTS="true"
fi

sudo -u postgres psql -v ON_ERROR_STOP=1 <<SQL
DO \$\$
BEGIN
   IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = '${DB_USER}') THEN
      CREATE ROLE ${DB_USER} WITH LOGIN PASSWORD '${DB_PASS}';
   ELSE
      ALTER ROLE ${DB_USER} WITH PASSWORD '${DB_PASS}';
   END IF;
END
\$\$;
SQL

if ! sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='${DB_NAME}'" | grep -q 1; then
  sudo -u postgres createdb -O "${DB_USER}" "${DB_NAME}"
fi
sudo -u postgres psql -v ON_ERROR_STOP=1 -c "GRANT ALL PRIVILEGES ON DATABASE ${DB_NAME} TO ${DB_USER};"
sudo -u postgres psql -v ON_ERROR_STOP=1 -d "${DB_NAME}" -c "GRANT ALL ON SCHEMA public TO ${DB_USER};"

DATABASE_URL="postgresql://${DB_USER}:${DB_PASS}@127.0.0.1:5432/${DB_NAME}"

# 4. Python Virtual Environment & Dependencies
echo "==> Setting up Python virtual environment & pip packages..."
cd "${REPO_ROOT}"
chown -R "${APP_USER}:${APP_GROUP}" "${REPO_ROOT}"

if [[ ! -x "${REPO_ROOT}/.venv/bin/python" ]]; then
  run_as_app python3 -m venv "${REPO_ROOT}/.venv"
fi
run_as_app "${REPO_ROOT}/.venv/bin/pip" install --upgrade pip wheel
run_as_app "${REPO_ROOT}/.venv/bin/pip" install -r "${REPO_ROOT}/requirements.txt"

# 5. Write Production .env
# Start with SSL redirect disabled until Certbot completes (prevents redirect loops before cert exists)
INITIAL_SSL_REDIRECT="False"
INITIAL_COOKIE_SECURE="False"
INITIAL_CSRF_ORIGINS="http://${DOMAIN}"
if [[ "${ENABLE_SSL}" == "true" ]]; then
  INITIAL_CSRF_ORIGINS="https://${DOMAIN},http://${DOMAIN}"
fi
if [[ "${CERT_EXISTS}" == "true" ]]; then
  INITIAL_SSL_REDIRECT="${EXISTING_SSL_REDIRECT:-True}"
  INITIAL_COOKIE_SECURE="${EXISTING_COOKIE_SECURE:-True}"
  if [[ "${INITIAL_SSL_REDIRECT}" == "True" ]]; then
    INITIAL_CSRF_ORIGINS="https://${DOMAIN}"
  fi
fi

echo "==> Writing ${ENV_FILE}..."
cat > "${ENV_FILE}" <<EOF
DJANGO_SECRET_KEY=${DJANGO_SECRET}
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=${DOMAIN},localhost,127.0.0.1
DJANGO_CSRF_TRUSTED_ORIGINS=${INITIAL_CSRF_ORIGINS}
DJANGO_SECURE_SSL_REDIRECT=${INITIAL_SSL_REDIRECT}
DJANGO_COOKIE_SECURE=${INITIAL_COOKIE_SECURE}
DJANGO_CSP_ENFORCE=True
DJANGO_TRUSTED_PROXY_COUNT=1
# Start with 300s on initial HTTPS rollout, then ramp to 31536000
DJANGO_SECURE_HSTS_SECONDS=${HSTS_SECONDS}
DATABASE_URL=${DATABASE_URL}
STATIC_URL=/static/
MEDIA_URL=/media/
EOF
chown "${APP_USER}:${APP_GROUP}" "${ENV_FILE}"
chmod 600 "${ENV_FILE}"

# 6. Migrations, Static Assets & Demo Data
echo "==> Running database migrations..."
run_as_app "${REPO_ROOT}/.venv/bin/python" "${REPO_ROOT}/manage.py" migrate --noinput

echo "==> Collecting static files..."
run_as_app "${REPO_ROOT}/.venv/bin/python" "${REPO_ROOT}/manage.py" collectstatic --noinput

export OBS_ADMIN_EMAIL="${ADMIN_EMAIL}"
export OBS_ADMIN_USERNAME="${ADMIN_USERNAME}"
export OBS_ADMIN_FIRST_NAME="${ADMIN_FIRST_NAME}"
export OBS_ADMIN_LAST_NAME="${ADMIN_LAST_NAME}"
export OBS_ADMIN_PASSWORD="${ADMIN_PASSWORD}"

if [[ "${LOAD_DEMO}" == "true" ]]; then
  echo "==> Loading reproducible demo dataset with your administrator account..."
  run_as_app_with_admin_env "${REPO_ROOT}/.venv/bin/python" "${REPO_ROOT}/manage.py" load_demo_data
else
  echo "==> Creating administrator account..."
  run_as_app_with_admin_env "${REPO_ROOT}/.venv/bin/python" "${REPO_ROOT}/manage.py" load_demo_data --admin-only
fi

unset OBS_ADMIN_PASSWORD ADMIN_PASSWORD

mkdir -p "${REPO_ROOT}/media"
chown -R "${APP_USER}:${APP_GROUP}" "${REPO_ROOT}/staticfiles" "${REPO_ROOT}/media"
# Allow Nginx (www-data) to traverse repo path and serve staticfiles/media cleanly
usermod -aG "${APP_GROUP}" www-data || true
chmod g+rx "${REPO_ROOT}" "${REPO_ROOT}/staticfiles" "${REPO_ROOT}/media"
if [[ -d "/home/${APP_USER}" && "${REPO_ROOT}" == "/home/${APP_USER}/"* ]]; then
  chmod g+rx "/home/${APP_USER}" || true
fi

# 7. Systemd Service
SYSTEMD_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
echo "==> Creating systemd service at ${SYSTEMD_FILE}..."
cat > "${SYSTEMD_FILE}" <<EOF
[Unit]
Description=Online Books System (Django + Gunicorn)
After=network.target postgresql.service
Requires=postgresql.service

[Service]
Type=exec
User=${APP_USER}
Group=www-data
WorkingDirectory=${REPO_ROOT}
EnvironmentFile=${ENV_FILE}
ExecStart=${REPO_ROOT}/.venv/bin/gunicorn \\
    --workers 3 \\
    --timeout 60 \\
    --bind 127.0.0.1:8000 \\
    --access-logfile - \\
    --error-logfile - \\
    config.wsgi:application
Restart=always
RestartSec=5
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}.service"
systemctl restart "${SERVICE_NAME}.service"

# 8. Ensure modern MIME types (AVIF & Web Manifest) exist for X-Content-Type-Options: nosniff
if [[ -f /etc/nginx/mime.types ]]; then
  if ! grep -q 'image/avif' /etc/nginx/mime.types; then
    sed -i 's|^}$|    image/avif avif;\n}|' /etc/nginx/mime.types
  fi
  if ! grep -q 'application/manifest+json' /etc/nginx/mime.types; then
    sed -i 's|^}$|    application/manifest+json webmanifest;\n}|' /etc/nginx/mime.types
  fi
fi

# 9. Nginx Reverse Proxy
NGINX_AVAILABLE="/etc/nginx/sites-available/${SERVICE_NAME}"
NGINX_ENABLED="/etc/nginx/sites-enabled/${SERVICE_NAME}"
echo "==> Configuring Nginx for ${DOMAIN}..."
cat > "${NGINX_AVAILABLE}" <<EOF
server {
    listen 80;
    server_name ${DOMAIN};

    client_max_body_size 10M;

    # Compression for text, CSS, JS, JSON, SVG, and Web Manifest assets
    gzip on;
    gzip_vary on;
    gzip_comp_level 5;
    gzip_min_length 256;
    gzip_types text/plain text/css application/javascript application/json image/svg+xml application/manifest+json;

    # Baseline edge security headers (repeated inside locations that call add_header)
    add_header X-Content-Type-Options "nosniff" always;
    add_header Permissions-Policy "camera=(), geolocation=(), microphone=(), payment=(), usb=()" always;

    # Content-hashed static assets (ManifestStaticFilesStorage) are safe to cache immutably.
    location ~* ^/static/.*\.[0-9a-f]{12}\.(css|js|woff2|svg|png|jpe?g|webp|avif)$ {
        rewrite ^/static/(.*)$ /\$1 break;
        root ${REPO_ROOT}/staticfiles;
        expires 30d;
        add_header Cache-Control "public, max-age=2592000, immutable";
        add_header X-Content-Type-Options "nosniff" always;
        add_header Cross-Origin-Resource-Policy "same-origin" always;
    }

    # Unhashed static assets (manifest.webmanifest, cover images referenced directly) revalidate cleanly.
    location /static/ {
        alias ${REPO_ROOT}/staticfiles/;
        expires 7d;
        add_header Cache-Control "public, max-age=604800, must-revalidate";
        add_header X-Content-Type-Options "nosniff" always;
        add_header Cross-Origin-Resource-Policy "same-origin" always;
    }

    location /media/ {
        alias ${REPO_ROOT}/media/;
        expires 7d;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Cross-Origin-Resource-Policy "same-origin" always;
        add_header Content-Security-Policy "sandbox" always;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_redirect off;
    }
}
EOF

ln -sf "${NGINX_AVAILABLE}" "${NGINX_ENABLED}"
if [[ -L /etc/nginx/sites-enabled/default ]]; then
  rm -f /etc/nginx/sites-enabled/default
fi

nginx -t
systemctl enable nginx
systemctl reload nginx

# 9. Firewall (UFW if active)
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  echo "==> Allowing Nginx HTTP/HTTPS traffic in UFW..."
  ufw allow 'Nginx Full' || true
fi

# 10. Optional Let's Encrypt HTTPS
SCHEME="http"
if [[ "${ENABLE_SSL}" == "true" ]]; then
  echo "==> Obtaining Let's Encrypt SSL certificate for ${DOMAIN}..."
  if [[ "${CERT_EXISTS}" == "true" ]]; then
    CERTBOT_ARGS=(--nginx -d "${DOMAIN}" --non-interactive --agree-tos --redirect --reinstall)
  else
    CERTBOT_ARGS=(--nginx -d "${DOMAIN}" --non-interactive --agree-tos --redirect)
  fi
  if [[ -n "${SSL_EMAIL}" ]]; then
    CERTBOT_ARGS+=(--email "${SSL_EMAIL}")
  else
    CERTBOT_ARGS+=(--register-unsafely-without-email)
  fi

  if certbot "${CERTBOT_ARGS[@]}"; then
    sed -i 's/^DJANGO_SECURE_SSL_REDIRECT=.*/DJANGO_SECURE_SSL_REDIRECT=True/' "${ENV_FILE}"
    sed -i 's/^DJANGO_COOKIE_SECURE=.*/DJANGO_COOKIE_SECURE=True/' "${ENV_FILE}"
    sed -i "s|^DJANGO_CSRF_TRUSTED_ORIGINS=.*|DJANGO_CSRF_TRUSTED_ORIGINS=https://${DOMAIN}|" "${ENV_FILE}"
    systemctl restart "${SERVICE_NAME}.service"
    SCHEME="https"
  else
    echo "WARNING: Certbot could not obtain a certificate right now (ensure DNS A-record points to this VM's external IP and GCP firewall allows ports 80 & 443)." >&2
    echo "         HTTP is live. Once DNS propagates, run:" >&2
    echo "         sudo certbot --nginx -d ${DOMAIN} && sudo sed -i -e 's/^DJANGO_SECURE_SSL_REDIRECT=.*/DJANGO_SECURE_SSL_REDIRECT=True/' -e 's/^DJANGO_COOKIE_SECURE=.*/DJANGO_COOKIE_SECURE=True/' ${ENV_FILE} && sudo systemctl restart ${SERVICE_NAME}" >&2
  fi
fi

echo "==> Running Django deployment checks..."
run_as_app "${REPO_ROOT}/.venv/bin/python" "${REPO_ROOT}/manage.py" check --deploy || true

# 11. Final Health Summary
echo ""
echo "=================================================================="
echo " Leaf & Spine deployment complete!"
echo "=================================================================="
echo " Live URL        : ${SCHEME}://${DOMAIN}"
echo " Admin Account   : ${ADMIN_EMAIL} (@${ADMIN_USERNAME})"
echo " Service Status  : $(systemctl is-active "${SERVICE_NAME}.service")"
echo " Nginx Status    : $(systemctl is-active nginx)"
echo " PostgreSQL      : $(systemctl is-active postgresql)"
echo " Service Logs    : sudo journalctl -u ${SERVICE_NAME} -f"
echo "=================================================================="
