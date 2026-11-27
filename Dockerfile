FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN addgroup --system app && adduser --system --ingroup app --home /app app

COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock

COPY --chown=app:app . .
RUN mkdir -p /app/media /app/staticfiles && chown app:app /app/media /app/staticfiles

USER app
RUN SECRET_KEY=build-only-not-for-runtime-build-only-not-for-runtime-0123456789 ALLOW_LOCAL_CACHE=True python manage.py collectstatic --noinput
EXPOSE 8000

CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--no-control-socket", "--workers", "3", "--timeout", "60", "--access-logfile", "-", "--access-logformat", "%(h)s %(m)s %(s)s %(B)s %(L)s", "--error-logfile", "-"]
