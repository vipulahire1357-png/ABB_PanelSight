"""Strict, environment-driven configuration.

Precedence: process environment > .env file > defaults.
Relative paths are resolved against the project root (folder containing main.py).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator, model_validator

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ConfigError(ValueError):
    """Raised when configuration is invalid or unsafe."""


_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    app_mode: Literal["demo", "development", "production"] = "demo"
    vision_provider: Literal["auto", "mock", "abby", "gemini"] = "auto"
    enable_provider_fallback: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    data_dir: Path = Path("data")
    output_dir: Path = Path("output")
    log_dir: Path = Path("data/logs")
    db_path: Path = Path("data/panelsight.db")
    references_dir: Path = Path("references")
    sample_images_dir: Path = Path("sample_images")

    # --- Abby (ABB internal gateway) ---
    abby_api_key: SecretStr = SecretStr("")
    abby_base_url: str = "https://api.abby.abb.com"
    abby_chat_path: str = "/api/v1/chat/completions"
    abby_auth_header: str = "Authorization"
    abby_auth_scheme: str = "Bearer"
    abby_model: str = ""
    abby_image_format: Literal["abby_file", "openai_url"] = "abby_file"
    abby_response_mode: Literal["json_object", "json_schema", "none"] = "json_object"
    abby_reasoning_effort: str = ""
    abby_max_output_tokens: int = Field(2048, ge=64, le=65536)
    abby_temperature: float = Field(0.0, ge=0.0, le=2.0)
    abby_send_correlation_header: bool = True

    # --- Native Gemini (google-genai SDK) ---
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = ""
    gemini_thinking_level: str = ""
    gemini_thinking_budget: Optional[int] = None
    gemini_explicit_cache: bool = False
    gemini_cache_min_tokens: int = Field(4096, ge=0)
    gemini_cache_ttl_s: int = Field(3600, ge=60, le=86400)
    gemini_max_output_tokens: int = Field(2048, ge=64, le=65536)
    gemini_data_approval_ref: str = ""

    # --- Execution ---
    max_concurrency: int = Field(3, ge=1, le=16)
    max_queue_size: int = Field(64, ge=1, le=10000)
    max_retries: int = Field(3, ge=0, le=10)
    invalid_response_retries: int = Field(1, ge=0, le=3)
    request_timeout_s: float = Field(120.0, gt=0, le=900)
    inspection_deadline_s: float = Field(900.0, gt=0, le=7200)
    backoff_base_s: float = Field(1.0, ge=0.0, le=60)
    backoff_max_s: float = Field(30.0, ge=0.0, le=600)
    verify_tls: bool = True
    ca_bundle: str = ""

    # --- Imaging ---
    max_long_side: int = Field(2048, ge=256, le=8192)
    jpeg_quality: int = Field(92, ge=50, le=100)
    crop_encoding: Literal["png", "jpeg"] = "png"
    crop_padding_px: int = Field(16, ge=0, le=500)
    max_file_mb: float = Field(40.0, gt=0, le=500)
    max_pixels: int = Field(60_000_000, ge=10_000, le=400_000_000)
    min_image_side: int = Field(400, ge=16)
    som_line_thickness: int = Field(2, ge=1, le=8)
    som_font_scale: float = Field(0.6, ge=0.3, le=3.0)

    # --- Feature flags ---
    enable_context_cache: bool = True
    enable_set_of_mark: bool = True
    enable_image_quality_check: bool = True
    enable_vision_proposals: bool = False
    reference_context_mode: Literal["structure", "none"] = "structure"
    allow_external_image_processing: bool = False
    authorized_reviewers: tuple[str, ...] = ()

    # --- Mock provider ---
    mock_scenario: Literal["truth", "invalid_response", "timeout", "rate_limit_then_ok",
                           "server_error", "auth_error", "missing_mark", "duplicate_mark",
                           "all_unreadable"] = "truth"
    mock_latency_s: float = Field(0.02, ge=0.0, le=30.0)

    @field_validator("abby_base_url")
    @classmethod
    def _https_only(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if not v.lower().startswith("https://"):
            raise ValueError("ABBY_BASE_URL must use https://")
        return v

    @field_validator("abby_chat_path")
    @classmethod
    def _path(cls, v: str) -> str:
        return "/" + v.strip().lstrip("/")

    @field_validator("gemini_thinking_level")
    @classmethod
    def _level(cls, v: str) -> str:
        v = v.strip().upper()
        allowed = {"", "MINIMAL", "LOW", "MEDIUM", "HIGH"}
        if v not in allowed:
            raise ValueError(f"GEMINI_THINKING_LEVEL must be one of {sorted(allowed)}")
        return v

    @model_validator(mode="after")
    def _safety(self) -> "Settings":
        if self.app_mode == "production":
            if self.vision_provider == "mock":
                raise ValueError("Production mode rejects the mock provider.")
            if not self.verify_tls:
                raise ValueError("Production mode requires VERIFY_TLS=true.")
            if self.mock_scenario != "truth":
                raise ValueError("MOCK_SCENARIO is not permitted in production.")
        if self.gemini_thinking_level and self.gemini_thinking_budget is not None:
            raise ValueError("Set GEMINI_THINKING_LEVEL or GEMINI_THINKING_BUDGET, not both.")
        return self

    # ---------- helpers ----------
    def resolve(self, p: Path) -> Path:
        return p if p.is_absolute() else (PROJECT_ROOT / p)

    @property
    def abby_endpoint(self) -> str:
        return self.abby_base_url + self.abby_chat_path

    @property
    def simulated(self) -> bool:
        return self.vision_provider == "mock" or (self.vision_provider == "auto" and
                (not self.abby_api_key.get_secret_value() or not self.abby_model))

    def secrets(self) -> list[str]:
        return [s for s in (self.abby_api_key.get_secret_value(), self.gemini_api_key.get_secret_value()) if s]

    def require_provider_ready(self) -> None:
        """Validate provider-specific prerequisites. Raises ConfigError."""
        if self.vision_provider == "auto":
            if self.abby_api_key.get_secret_value() and self.abby_model:
                return
            if self.app_mode == "demo":
                return
            raise ConfigError("Auto provider requires Abby credentials/model, or APP_MODE=demo for simulation.")
        if self.vision_provider == "abby":
            if not self.abby_api_key.get_secret_value():
                raise ConfigError("ABBY_API_KEY is required for VISION_PROVIDER=abby.")
            if not self.abby_model:
                raise ConfigError("ABBY_MODEL must be set to a model ID verified in the Abby developer docs.")
        elif self.vision_provider == "gemini":
            if not self.gemini_api_key.get_secret_value():
                raise ConfigError("GEMINI_API_KEY is required for VISION_PROVIDER=gemini.")
            if not self.gemini_model:
                raise ConfigError("GEMINI_MODEL must be set explicitly (no default model is assumed).")
            if not self.allow_external_image_processing:
                raise ConfigError("Native Gemini sends images outside ABB. Set ALLOW_EXTERNAL_IMAGE_PROCESSING=true "
                                  "only with documented authorization.")
            if self.app_mode == "production" and not self.gemini_data_approval_ref:
                raise ConfigError("Production Gemini use requires GEMINI_DATA_APPROVAL_REF (authorization reference).")

    def safe_dict(self) -> dict[str, Any]:
        d = self.model_dump(mode="json")
        for k in ("abby_api_key", "gemini_api_key"):
            d[k] = "***set***" if getattr(self, k).get_secret_value() else ""
        return d

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.output_dir, self.log_dir):
            self.resolve(p).mkdir(parents=True, exist_ok=True)
        self.resolve(self.db_path).parent.mkdir(parents=True, exist_ok=True)


def _parse_value(field: str, raw: str) -> Any:
    info = Settings.model_fields[field]
    ann = str(info.annotation)
    raw = raw.strip()
    if info.annotation is bool:
        low = raw.lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
        raise ConfigError(f"{field.upper()} must be a boolean, got {raw!r}")
    if "tuple" in ann:
        return tuple(x.strip() for x in raw.split(",") if x.strip())
    if "Optional[int]" in ann or "int | None" in ann:
        return None if raw == "" else raw
    return raw


def load_settings(env_file: Optional[Path] = None, overrides: Optional[dict[str, Any]] = None,
                  use_os_environ: bool = True) -> Settings:
    env_file = env_file or (PROJECT_ROOT / ".env")
    values: dict[str, Any] = {}
    file_vals: dict[str, str] = {}
    if env_file and Path(env_file).is_file():
        from dotenv import dotenv_values
        file_vals = {k: v for k, v in dotenv_values(env_file).items() if v is not None}
    for field in Settings.model_fields:
        key = field.upper()
        raw = None
        if use_os_environ and key in os.environ:
            raw = os.environ[key]
        elif key in file_vals:
            raw = file_vals[key]
        if raw is None:
            continue
        if raw.strip() == "" and Settings.model_fields[field].annotation not in (bool,) and field not in (
                "abby_api_key", "gemini_api_key", "abby_model", "gemini_model", "abby_reasoning_effort",
                "gemini_thinking_level", "gemini_data_approval_ref", "ca_bundle", "abby_auth_scheme"):
            continue  # empty -> keep default
        values[field] = _parse_value(field, raw)
    if overrides:
        values.update(overrides)
    try:
        return Settings(**values)
    except ValidationError as exc:
        msgs = "; ".join(f"{'.'.join(map(str, e['loc'])).upper() or 'CONFIG'}: {e['msg']}" for e in exc.errors())
        raise ConfigError(f"Invalid configuration: {msgs}") from None
