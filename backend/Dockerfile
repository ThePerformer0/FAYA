FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Dépendances système pour PostgreSQL/pg_dump et GeoDjango (PostGIS / GDAL / GEOS / PROJ)
RUN apt-get update && apt-get install -y --no-install-recommends \
    binutils \
    gdal-bin \
    libgdal-dev \
    libgeos-dev \
    libproj-dev \
    libpq-dev \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml ./
COPY apps ./apps
COPY config ./config
COPY manage.py ./
COPY static ./static
COPY templates ./templates
COPY entrypoint.sh ./

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir ".[storage,push]" && \
    chmod +x /app/entrypoint.sh && \
    groupadd --system faya && \
    useradd --system --gid faya --home /app faya && \
    mkdir -p /app/staticfiles /app/media /app/backups && \
    chown -R faya:faya /app

USER faya

EXPOSE 8000

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "60"]
