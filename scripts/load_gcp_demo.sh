#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
if [[ $EUID == 0 ]]; then
    echo "Run the local demo as an unprivileged development user." >&2
    exit 1
fi
python_bin="${PYTHON_BIN:-.venv/bin/python}"
"$python_bin" manage.py shell -c 'from django.conf import settings; import sys; sys.exit(0 if settings.ALLOW_DEMO_DATA else "Demo loading requires local debug mode.")'
"$python_bin" manage.py migrate --noinput
"$python_bin" manage.py load_demo_data
