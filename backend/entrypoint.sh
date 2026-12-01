#!/bin/sh
set -eu

if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
    echo "[faya] Applying database migrations..."
    python manage.py migrate --noinput
fi

if [ "${RUN_COLLECTSTATIC:-0}" = "1" ]; then
    echo "[faya] Collecting static files..."
    python manage.py collectstatic --noinput --clear
fi

exec "$@"
