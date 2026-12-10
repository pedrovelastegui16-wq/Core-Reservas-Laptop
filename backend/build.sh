#!/usr/bin/env bash
set -o errexit
set -o nounset

python -m pip install -r requirements.txt
python manage.py collectstatic --noinput
# El plan gratuito no tiene consola ni pre-deploy: se ejecuta durante el build.
python manage.py migrate --noinput
python manage.py preparar_despliegue
