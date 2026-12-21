"""Fail-closed settings for an approved HTTPS deployment."""
import os
from pathlib import Path
from urllib.parse import urlsplit
from django.core.exceptions import ImproperlyConfigured
from .settings import *


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"{name} is required for production.")
    return value


SECRET_KEY = required("PANELSIGHT_DJANGO_SECRET")
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 12 or any(
        word in SECRET_KEY.lower() for word in ("development-only", "changeme", "placeholder", "change-before")):
    raise ImproperlyConfigured("Provide a strong, unique Django secret.")
DEBUG = False
PANELSIGHT_REQUIRE_AUTH = True
if not PANELSIGHT_REQUIRE_WIRING_SIGNATURE:
    raise ImproperlyConfigured("Production requires approved wiring signatures for new hierarchical references.")
ALLOWED_HOSTS = [h.strip() for h in required("PANELSIGHT_ALLOWED_HOSTS").split(",") if h.strip()]
if not ALLOWED_HOSTS or any(h.startswith(".") or any(c in h for c in "*/?#@") or
                            any(c.isspace() for c in h) for h in ALLOWED_HOSTS):
    raise ImproperlyConfigured("Provide explicit host names.")
CSRF_TRUSTED_ORIGINS = [v.strip() for v in os.environ.get("PANELSIGHT_CSRF_TRUSTED_ORIGINS", "").split(",") if v.strip()]
def valid_origin(value):
    try:
        parsed = urlsplit(value)
        return (parsed.scheme == "https" and bool(parsed.hostname) and "*" not in value and
                not parsed.username and not parsed.password and not parsed.path and
                not parsed.query and not parsed.fragment and parsed.port != 0)
    except ValueError:
        return False


if any(not valid_origin(v) for v in CSRF_TRUSTED_ORIGINS):
    raise ImproperlyConfigured("Trusted origins must be explicit HTTPS origins.")
for name in ("PANELSIGHT_DATABASE_PATH", "PANELSIGHT_REFERENCE_ROOT", "PANELSIGHT_MEDIA_ROOT"):
    if not Path(required(name)).is_absolute():
        raise ImproperlyConfigured(f"{name} must be an absolute persistent path.")
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3",
                         "NAME": Path(required("PANELSIGHT_DATABASE_PATH")), "OPTIONS": {"timeout": 20}}}
REFERENCE_ROOT = Path(required("PANELSIGHT_REFERENCE_ROOT"))
MEDIA_ROOT = Path(required("PANELSIGHT_MEDIA_ROOT"))
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SECURE_SSL_REDIRECT = True
SECURE_REFERRER_POLICY = "same-origin"
try:
    SECURE_HSTS_SECONDS = int(os.environ.get("PANELSIGHT_HSTS_SECONDS", "0"))
except ValueError:
    raise ImproperlyConfigured("PANELSIGHT_HSTS_SECONDS must be a nonnegative integer.") from None
if SECURE_HSTS_SECONDS < 0:
    raise ImproperlyConfigured("PANELSIGHT_HSTS_SECONDS must be a nonnegative integer.")
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
from inspection_engine import load_settings as load_engine_settings
_engine_settings = load_engine_settings()
if not _engine_settings.verify_ssl:
    raise ImproperlyConfigured("ABBY TLS verification is required in production.")
if _engine_settings.model != "gemini-3.8-flash":
    raise ImproperlyConfigured("Production requires the approved ABBY model.")
if _engine_settings.strict_schema or _engine_settings.reasoning_effort is not None:
    raise ImproperlyConfigured("Unverified ABBY schema and reasoning controls must remain disabled in production.")
LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "formatters": {"structured": {"()": "webapp.observability.StructuredFormatter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "structured"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"django": {"handlers": ["console"], "level": "INFO", "propagate": False}},
}
