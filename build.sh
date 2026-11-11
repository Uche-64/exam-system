#!/usr/bin/env bash
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
# Creates the first admin from the DJANGO_SUPERUSER_* settings; harmless if it already exists.
python manage.py createsuperuser --no-input || echo "Superuser already exists or is not configured; continuing."
