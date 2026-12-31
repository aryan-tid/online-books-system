#!/usr/bin/env bash
# Dedicated Ubuntu/Debian VM. Publish only a verified TLS virtual host.
set -euo pipefail
umask 027
export LC_ALL=C
source_dir="$(cd "$(dirname "$0")/.." && pwd)"
domain="" email="" admin_email="" username=admin first=Store last="" interactive=true
password="${OBS_ADMIN_PASSWORD:-}"
unset OBS_ADMIN_PASSWORD

fail() { printf '%s\n' "$*" >&2; exit 1; }
while (($#)); do
    case "$1" in
        --domain) domain="${2:?Missing domain}"; shift 2 ;;
        --email) email="${2:?Missing certificate email}"; shift 2 ;;
        --admin-email) admin_email="${2:?Missing administrator email}"; shift 2 ;;
        --admin-username) username="${2:?Missing username}"; shift 2 ;;
        --admin-first-name) first="${2:?Missing first name}"; shift 2 ;;
        --admin-last-name) last="${2:?Missing last name}"; shift 2 ;;
        --skip-demo) shift ;; # Always disabled.
        -y|--yes) interactive=false; shift ;;
        -h|--help)
            echo "Usage: sudo bash scripts/install_gcp.sh --domain books.example.com --admin-email owner@example.com [--email address] [--admin-username name] [--admin-first-name name] [--admin-last-name name] [--yes]"
            exit 0 ;;
        *) fail "Unsupported option: $1. HTTPS is required." ;;
    esac
done
if $interactive; then
    [[ -n $domain ]] || read -r -p "Public DNS name: " domain
    [[ -n $admin_email ]] || read -r -p "Administrator email: " admin_email
    if [[ -z $password ]]; then
        read -r -s -p "Initial password (12+ characters, blank for existing installations): " password
        echo
    fi
fi
email="${email:-$admin_email}"
[[ ${#domain} -le 253 && $domain =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ ]] || fail "Invalid public DNS name."
[[ $email =~ ^[a-zA-Z0-9._%+-]+@[^[:space:]@]+$ && -n $admin_email ]] || fail "Provide valid email addresses."
[[ $EUID == 0 ]] || fail "Run this installer with sudo."
command -v apt-get >/dev/null || fail "Requires Ubuntu or Debian."
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y python3 python3-venv postgresql nginx certbot redis-server openssl curl rsync
python3 -c 'import sys; sys.exit(0 if (3,12) <= sys.version_info[:2] <= (3,14) else "Use Python 3.12–3.14.")'

base=/opt/leaf-spine
envfile=/etc/leaf-spine.env
site=/etc/nginx/sites-available/online-books-system
systemctl enable --now postgresql nginx
for account in obs_migrate obs_runtime; do
    if ! id "$account" >/dev/null 2>&1; then
        useradd --system --user-group --no-create-home --shell /usr/sbin/nologin "$account"
    fi
done
# Peer authentication on the local PostgreSQL socket. Never interpolate a password into SQL.
runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 <<'SQL'
SELECT 'CREATE ROLE obs_migrate LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='obs_migrate') \gexec
SELECT 'CREATE ROLE obs_runtime LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='obs_runtime') \gexec
SELECT 'CREATE DATABASE online_books_system OWNER obs_migrate'
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname='online_books_system') \gexec
\connect online_books_system
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_database WHERE datname=current_database() AND datdba='obs_migrate'::regrole) THEN
        RAISE EXCEPTION 'Legacy database detected. Back up and migrate ownership to obs_migrate before deploying.';
    END IF;
END $$;
REVOKE ALL ON DATABASE online_books_system FROM PUBLIC;
GRANT CONNECT ON DATABASE online_books_system TO obs_runtime;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO obs_migrate;
GRANT USAGE ON SCHEMA public TO obs_runtime;
SQL

# Install a new release without executing repository code as root.
install -d -m 0755 "$base" "$base/releases" /var/lib/leaf-spine /var/www/leaf-acme
install -d -m 0750 -o obs_runtime -g www-data /var/lib/leaf-spine/media
release="$(mktemp -d "$base/releases/release.XXXXXXXX")"
chown obs_migrate:obs_migrate "$release"
chmod 0755 "$release"
cd "$source_dir"
rsync -rpog --exclude=__pycache__ --chmod=D755,F644 --chown=obs_migrate:obs_migrate \
    apps config static templates manage.py requirements.txt "$release/"
cd "$release"
runuser -u obs_migrate -- python3 -m venv .venv
runuser -u obs_migrate -- .venv/bin/python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt
runuser -u obs_migrate -- .venv/bin/python -m pip check

hsts_seconds=300 hsts_subdomains=False hsts_preload=False
if [[ -f $envfile ]]; then
    hsts_seconds="$(sed -n 's/^DJANGO_SECURE_HSTS_SECONDS=//p' "$envfile")"
    hsts_subdomains="$(sed -n 's/^DJANGO_HSTS_INCLUDE_SUBDOMAINS=//p' "$envfile")"
    hsts_preload="$(sed -n 's/^DJANGO_HSTS_PRELOAD=//p' "$envfile")"
    [[ $hsts_seconds =~ ^[0-9]+$ && $hsts_subdomains =~ ^(True|False)$ && $hsts_preload =~ ^(True|False)$ ]] \
        || fail "Invalid HSTS configuration in $envfile"
    secret="$(sed -n 's/^DJANGO_SECRET_KEY=//p' "$envfile")"
    [[ $secret =~ ^[a-f0-9]{96}$ ]] || fail "Invalid existing secret in $envfile"
else
    secret="$(openssl rand -hex 48)"
fi
# Use a dedicated Redis process with a private socket and no TCP listener.
cat > /etc/systemd/system/leaf-cache.service <<'UNIT'
[Unit]
Description=Leaf and Spine rate-limit cache
[Service]
User=redis
Group=obs_runtime
RuntimeDirectory=leaf-cache
RuntimeDirectoryMode=0750
ExecStart=/usr/bin/redis-server --port 0 --unixsocket /run/leaf-cache/redis.sock --unixsocketperm 770 --save "" --maxmemory 128mb --maxmemory-policy noeviction
Restart=on-failure
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now leaf-cache
install -m 0600 /dev/null "$envfile.new"
cat > "$envfile.new" <<EOF
DJANGO_SECRET_KEY=$secret
DJANGO_ENV=production
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=$domain
DJANGO_CSRF_TRUSTED_ORIGINS=https://$domain
DJANGO_TRUSTED_PROXY_COUNT=1
DJANGO_SECURE_HSTS_SECONDS=$hsts_seconds
DJANGO_HSTS_INCLUDE_SUBDOMAINS=$hsts_subdomains
DJANGO_HSTS_PRELOAD=$hsts_preload
DATABASE_URL=postgresql:///online_books_system
CACHE_URL=unix:///run/leaf-cache/redis.sock
MEDIA_ROOT=/var/lib/leaf-spine/media
EOF
# Only generated values and the strictly validated DNS name are present.
set -a
# shellcheck source=/dev/null
source "$envfile.new"
set +a
manage() { runuser -u obs_migrate -- .venv/bin/python manage.py "$@"; }
manage check --deploy --fail-level WARNING
manage collectstatic --noinput
manage migrate --noinput
OBS_ADMIN_EMAIL="$admin_email" OBS_ADMIN_USERNAME="$username" OBS_ADMIN_PASSWORD="$password" \
    OBS_ADMIN_FIRST_NAME="$first" OBS_ADMIN_LAST_NAME="$last" manage bootstrap_admin
unset password
runuser -u postgres -- psql -X -d online_books_system -v ON_ERROR_STOP=1 <<'SQL'
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO obs_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO obs_runtime;
REVOKE INSERT, UPDATE, DELETE ON django_migrations, auth_permission, auth_group, auth_group_permissions FROM obs_runtime;
-- Django removes dependent rows when an operator deletes a customer account.
REVOKE INSERT, UPDATE ON accounts_user_groups, accounts_user_user_permissions FROM obs_runtime;
REVOKE UPDATE, DELETE ON dashboard_operationlog, orders_orderitem FROM obs_runtime;
REVOKE DELETE ON orders_order, orders_payment FROM obs_runtime;
REVOKE INSERT ON otp_totp_totpdevice FROM obs_runtime;
REVOKE UPDATE ON orders_order, orders_payment FROM obs_runtime;
GRANT UPDATE(status, paid_at) ON orders_payment TO obs_runtime;
GRANT UPDATE(status, coupon_id) ON orders_order TO obs_runtime;
SQL
chmod -R a+rX "$release"
runuser -u obs_runtime -- .venv/bin/python manage.py shell -c \
    'from django.core.cache import cache; from django.db import connection; connection.ensure_connection(); cache.set("ready",1,10); assert cache.get("ready")==1'
mv "$envfile.new" "$envfile"
ln -sfn "$release" "$base/current"
unset DJANGO_SECRET_KEY secret

if command -v ufw >/dev/null && grep -q 'Status: active' <<<"$(ufw status)"; then
    ufw allow 'Nginx Full'
fi
# Before certificate issuance port 80 serves ACME challenges only.
cat > "$site.new" <<EOF
server {
    listen 80;
    server_name $domain;
    location ^~ /.well-known/acme-challenge/ { root /var/www/leaf-acme; }
    location / { return 301 https://$domain\$request_uri; }
}
EOF
if [[ ! -f $site || ! -f /etc/letsencrypt/live/$domain/fullchain.pem ]]; then
    install -m 0644 "$site.new" "$site"
    ln -sfn "$site" /etc/nginx/sites-enabled/online-books-system
    nginx -t
    systemctl reload nginx
fi
certbot certonly --non-interactive --agree-tos --webroot -w /var/www/leaf-acme \
    --email "$email" -d "$domain" --cert-name "$domain" --keep-until-expiring \
    --deploy-hook 'systemctl reload nginx'
openssl x509 -in "/etc/letsencrypt/live/$domain/fullchain.pem" -noout -checkend 86400

cat >> "$site.new" <<EOF
server {
    listen 443 ssl;
    server_name $domain;
    ssl_certificate /etc/letsencrypt/live/$domain/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/$domain/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    if (\$host != "$domain") { return 421; }
    client_max_body_size 3m;
    gzip on;
    gzip_types text/css application/javascript application/json image/svg+xml application/manifest+json;
    location ~ "^/static/(.+\.[0-9a-f]{12}\.(?:css|js|woff2|svg|png|jpe?g|webp|avif))$" {
        alias $release/staticfiles/\$1;
        add_header Cache-Control "public, max-age=2592000, immutable";
        add_header X-Content-Type-Options nosniff always;
    }
    location /static/ {
        alias $release/staticfiles/;
        add_header Cache-Control "no-cache";
        add_header X-Content-Type-Options nosniff always;
    }
    location /media/ {
        alias /var/lib/leaf-spine/media/;
        disable_symlinks on;
        add_header X-Content-Type-Options nosniff always;
        add_header Content-Security-Policy sandbox always;
        add_header Cross-Origin-Resource-Policy same-origin always;
    }
    proxy_set_header Host $domain;
    proxy_set_header X-Forwarded-Host "";
    proxy_set_header X-Forwarded-For \$remote_addr;
    proxy_set_header X-Forwarded-Proto https;
    # One-time credentials can occur in the request path or login return URL.
    location ~ ^/accounts/(password/reset|email/confirm|login)/ {
        access_log off;
        proxy_pass http://unix:/run/leaf-spine/web.sock;
    }
    location = /core/csp-report/ {
        client_max_body_size 16k;
        proxy_pass http://unix:/run/leaf-spine/web.sock;
    }
    location / { proxy_pass http://unix:/run/leaf-spine/web.sock; }
}
EOF
cat > /etc/systemd/system/online-books-system.service <<EOF
[Unit]
Description=Leaf and Spine
After=postgresql.service leaf-cache.service
Requires=postgresql.service leaf-cache.service
[Service]
User=obs_runtime
Group=www-data
SupplementaryGroups=obs_runtime
WorkingDirectory=$release
EnvironmentFile=$envfile
EnvironmentFile=-/etc/leaf-spine-mail.env
RuntimeDirectory=leaf-spine
RuntimeDirectoryMode=0750
UMask=0027
ExecStart=$release/.venv/bin/gunicorn --workers 3 --no-control-socket --timeout 60 --umask 007 --bind unix:/run/leaf-spine/web.sock config.wsgi:application
ExecStartPre=$release/.venv/bin/python manage.py check --deploy --fail-level WARNING
NoNewPrivileges=true
PrivateTmp=true
PrivateDevices=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/var/lib/leaf-spine/media
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/leaf-purge.service <<EOF
[Unit]
Description=Remove expired Leaf and Spine form receipts
[Service]
Type=oneshot
User=obs_runtime
WorkingDirectory=$release
EnvironmentFile=$envfile
ExecStart=$release/.venv/bin/python manage.py purge_submissions
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
EOF
cat > /etc/systemd/system/leaf-purge.timer <<'UNIT'
[Unit]
Description=Daily Leaf and Spine receipt cleanup
[Timer]
OnCalendar=daily
Persistent=true
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now leaf-purge.timer
systemctl enable online-books-system
systemctl restart online-books-system
mv "$site.new" "$site"
ln -sfn "$site" /etc/nginx/sites-enabled/online-books-system
nginx -t
systemctl reload nginx
status="$(curl --fail --silent --show-error --retry 5 --retry-connrefused --output /dev/null \
    --write-out '%{http_code}' --resolve "$domain:443:127.0.0.1" "https://$domain/")"
[[ $status == 200 ]] || fail "HTTPS readiness returned $status."
systemctl is-active --quiet online-books-system
echo "Leaf & Spine is ready at https://$domain/"
echo "Before the first administrator login, follow the README to enroll an authenticator in a private terminal."
