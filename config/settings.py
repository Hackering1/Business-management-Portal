import os
from pathlib import Path
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DEBUG = os.getenv("DEBUG", "False").strip().lower() == "true"
SECRET_KEY = os.getenv("SECRET_KEY", "").strip()
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "development-only-insecure-key-do-not-deploy"
    else:
        raise ImproperlyConfigured("Set a strong SECRET_KEY in the environment before running with DEBUG=False.")
if not DEBUG and SECRET_KEY in {"replace-this-with-a-long-random-secret", "development-only-insecure-key-do-not-deploy"}:
    raise ImproperlyConfigured("Replace the example SECRET_KEY before running with DEBUG=False.")
ALLOWED_HOSTS = [x.strip() for x in os.getenv("ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if x.strip()]
# Number of trusted reverse proxies in front of Django (Caddy in docker-compose = 1).
# Used to read the real client address from X-Forwarded-For for throttling and audit.
# Leave at 0 when Django is reached directly, so a forged header is never trusted.
TRUSTED_PROXY_COUNT = int(os.getenv("TRUSTED_PROXY_COUNT", "0") or 0)
CSRF_TRUSTED_ORIGINS = [x.strip() for x in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",") if x.strip()]

INSTALLED_APPS = [
    "config.admin_site.PlatformAdminConfig", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "core", "accounts", "companies", "clients", "vendors", "enquiries",
    "documents", "quotations", "purchase_orders", "invoices", "payments", "reports", "inventory.apps.InventoryConfig",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "companies.middleware.ActiveCompanyMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.debug",
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "companies.context_processors.company_context",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

db_options = {}
db_sslmode = os.getenv("DB_SSLMODE", "").strip()
if db_sslmode:
    db_options["sslmode"] = db_sslmode
db_sslrootcert = os.getenv("DB_SSLROOTCERT", "").strip()
if db_sslrootcert:
    db_options["sslrootcert"] = db_sslrootcert
DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql",
    "NAME": os.getenv("DB_NAME", "bmp_db"),
    "USER": os.getenv("DB_USER", "bmp_user"),
    "PASSWORD": os.getenv("DB_PASSWORD", ""),
    "HOST": os.getenv("DB_HOST", "127.0.0.1"),
    "PORT": os.getenv("DB_PORT", "5432"),
    "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "60")),
    "CONN_HEALTH_CHECKS": True,
    "OPTIONS": db_options,
}}

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"
PASSWORD_RESET_TIMEOUT = 60 * 60  # one-hour, single-use Django reset tokens

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"] if (BASE_DIR / "static").exists() else []
MEDIA_URL = "media/"
MEDIA_ROOT = Path(os.getenv("BIZSUITE_MEDIA_ROOT") or BASE_DIR / "media")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend",
)
if not DEBUG and EMAIL_BACKEND == "django.core.mail.backends.console.EmailBackend":
    raise ImproperlyConfigured("Console email is disabled outside development.")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "portal@example.com")
MS_GRAPH_TENANT_ID = os.getenv("MS_GRAPH_TENANT_ID", "").strip()
MS_GRAPH_CLIENT_ID = os.getenv("MS_GRAPH_CLIENT_ID", "").strip()
MS_GRAPH_CLIENT_SECRET = os.getenv("MS_GRAPH_CLIENT_SECRET", "").strip()
MS_GRAPH_SENDER_EMAIL = os.getenv("MS_GRAPH_SENDER_EMAIL", "").strip()
MS_GRAPH_SCOPE = os.getenv("MS_GRAPH_SCOPE", "https://graph.microsoft.com/.default").strip()
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() == "true"
EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "20"))
DOCUMENT_EMAIL_ENCRYPTION_KEY = os.getenv("DOCUMENT_EMAIL_ENCRYPTION_KEY", "").strip()
GOOGLE_MAIL_CLIENT_ID = os.getenv("GOOGLE_MAIL_CLIENT_ID", "").strip()
GOOGLE_MAIL_CLIENT_SECRET = os.getenv("GOOGLE_MAIL_CLIENT_SECRET", "").strip()
GOOGLE_MAIL_REDIRECT_URI = os.getenv("GOOGLE_MAIL_REDIRECT_URI", "").strip()


# Authentication throttling must use a shared cache in multi-worker production.
# Set REDIS_URL to enable Redis; local development falls back to per-process memory.
REDIS_URL = os.getenv("REDIS_URL", "").strip()
if REDIS_URL:
    CACHES = {"default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": REDIS_URL,
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "SOCKET_CONNECT_TIMEOUT": 3,
            "SOCKET_TIMEOUT": 3,
        },
        "KEY_PREFIX": "bizsuite",
    }}
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "bizsuite-auth-throttle"}}

from .security import validate_production_settings  # noqa: E402
validate_production_settings(
    debug=DEBUG, secret_key=SECRET_KEY, redis_url=REDIS_URL,
    allow_local_cache=os.getenv("ALLOW_LOCAL_CACHE", "False").strip().lower() == "true",
)

# Bound in-memory upload and request sizes. Company logos are additionally
# validated by CompanyProfileForm before being stored.
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FILE_UPLOAD_PERMISSIONS = 0o640
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o750

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", "True").strip().lower() == "true"
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv("SECURE_HSTS_INCLUDE_SUBDOMAINS", "False").lower() == "true"
    SECURE_HSTS_PRELOAD = os.getenv("SECURE_HSTS_PRELOAD", "False").lower() == "true"

# Trust forwarded-protocol headers only when an operator explicitly configures
# the trusted TLS-terminating proxy. Docker Compose sets this for Caddy.
proxy_header_value = os.getenv("SECURE_PROXY_SSL_HEADER", "").strip()
if proxy_header_value:
    proxy_header = proxy_header_value.split(",", 1)
    if len(proxy_header) != 2 or not all(part.strip() for part in proxy_header):
        raise ImproperlyConfigured("SECURE_PROXY_SSL_HEADER must be 'META_HEADER,secure_value'.")
    SECURE_PROXY_SSL_HEADER = (proxy_header[0].strip(), proxy_header[1].strip())

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"redact_reset_paths": {"()": "config.logging_filters.RedactResetPath"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "filters": ["redact_reset_paths"]}},
    "root": {"handlers": ["console"], "level": os.getenv("LOG_LEVEL", "INFO").upper()},
    "loggers": {
        "django.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "django.contrib.auth": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "django.security": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "documents.emailing": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
