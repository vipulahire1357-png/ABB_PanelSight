"""Local-first Django configuration for ABB PanelSight Phase 2."""
from __future__ import annotations

import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured
from dotenv import dotenv_values
from .dev_secret import development_secret

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get("PANELSIGHT_DEBUG", "true").lower() in {"1", "true", "yes"}
if not DEBUG and os.environ.get("DJANGO_SETTINGS_MODULE", "panelsight.settings") == "panelsight.settings":
    raise ImproperlyConfigured("Use panelsight.production for production deployment.")
_env_file = BASE_DIR / ".env"
_file_secret = dotenv_values(_env_file).get("PANELSIGHT_DJANGO_SECRET") if _env_file.is_file() else None
_production = os.environ.get("DJANGO_SETTINGS_MODULE") == "panelsight.production"
SECRET_KEY = (os.environ.get("PANELSIGHT_DJANGO_SECRET") or _file_secret or
              ("" if _production else development_secret(BASE_DIR)))
PANELSIGHT_ADVANCED_PREVIEW = os.environ.get("PANELSIGHT_ADVANCED_PREVIEW", "").lower() in {"1", "true", "yes"}
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("PANELSIGHT_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if h.strip()]
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "webapp.apps.WebappConfig",
]
MIDDLEWARE = [
    "webapp.observability.TimingMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "webapp.access.AccessMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "panelsight.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [], "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request", "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "webapp.access.role_context",
    ]},
}]
WSGI_APPLICATION = "panelsight.wsgi.application"
ASGI_APPLICATION = "panelsight.asgi.application"
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "data" / "panelsight.sqlite3", "OPTIONS": {"timeout": 20}}}
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 14}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "static-collected"
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("PANELSIGHT_MEDIA_ROOT", BASE_DIR / "data" / "drafts"))
REFERENCE_ROOT = Path(os.environ.get("PANELSIGHT_REFERENCE_ROOT", BASE_DIR / "Inspection History"))
PANELSIGHT_COMPARISON_CONFIG = os.environ.get("PANELSIGHT_COMPARISON_CONFIG") or None
PANELSIGHT_HIERARCHICAL_COMPARISON_CONFIG = os.environ.get("PANELSIGHT_HIERARCHICAL_COMPARISON_CONFIG") or None
PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG = os.environ.get("PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG") or None
PANELSIGHT_WIRING_COMPARISON_CONFIG = os.environ.get("PANELSIGHT_WIRING_COMPARISON_CONFIG") or None
PANELSIGHT_ABSENCE_VERIFICATION_CONFIG = os.environ.get("PANELSIGHT_ABSENCE_VERIFICATION_CONFIG") or None
PANELSIGHT_REQUIRE_WIRING_SIGNATURE = os.environ.get("PANELSIGHT_REQUIRE_WIRING_SIGNATURE", "1").lower() in {"1", "true", "yes"}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/accounts/login/"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 55 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
