"""Production hardening overlay for the shared PanelSight settings."""
import os

from .settings import *  # noqa: F403

DEBUG = False
if not os.getenv("PANEL_SECRET_KEY", "").strip() or SECRET_KEY == "development-unsafe-local-only-change-me":
    raise RuntimeError("PANEL_SECRET_KEY must be configured for production.")
if not ALLOWED_HOSTS or ALLOWED_HOSTS == ["localhost", "127.0.0.1"]:
    raise RuntimeError("Set PANEL_ALLOWED_HOSTS to the production host names.")

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = os.getenv("PANEL_SECURE_SSL_REDIRECT", "true").lower() == "true"
SECURE_HSTS_SECONDS = int(os.getenv("PANEL_HSTS_SECONDS", "0"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_SECONDS > 0
SECURE_HSTS_PRELOAD = False
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if os.getenv(
    "PANEL_TRUST_PROXY_SSL", "false").lower() == "true" else None
