from pathlib import Path

import pytest

from panelsight.config import ConfigError, load_settings
from tests.conftest import make_settings


def test_defaults_are_demo_mock(tmp_path):
    s = load_settings(env_file=Path("__none__"), use_os_environ=False)
    assert s.app_mode == "demo" and s.vision_provider == "mock" and s.max_concurrency == 3
    assert s.verify_tls is True and s.allow_external_image_processing is False


def test_production_rejects_mock(tmp_path):
    with pytest.raises(ConfigError, match="mock"):
        make_settings(tmp_path, app_mode="production", vision_provider="mock")


def test_production_rejects_insecure_tls(tmp_path):
    with pytest.raises(ConfigError, match="VERIFY_TLS"):
        make_settings(tmp_path, app_mode="production", vision_provider="abby", verify_tls=False)


def test_invalid_values_rejected(tmp_path):
    with pytest.raises(ConfigError):
        make_settings(tmp_path, max_concurrency=0)
    with pytest.raises(ConfigError, match="https"):
        make_settings(tmp_path, abby_base_url="http://api.example")
    with pytest.raises(ConfigError):
        make_settings(tmp_path, gemini_thinking_level="TURBO")
    with pytest.raises(ConfigError):
        make_settings(tmp_path, unknown_key=1)


def test_env_file_parsing_and_precedence(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("MAX_CONCURRENCY=5\nENABLE_SET_OF_MARK=false\nAUTHORIZED_REVIEWERS=a.b, c.d\nABBY_MODEL=\n")
    s = load_settings(env_file=env, use_os_environ=False)
    assert s.max_concurrency == 5 and s.enable_set_of_mark is False
    assert s.authorized_reviewers == ("a.b", "c.d")
    monkeypatch.setenv("MAX_CONCURRENCY", "2")
    assert load_settings(env_file=env).max_concurrency == 2
    env.write_text("ENABLE_SET_OF_MARK=maybe\n")
    with pytest.raises(ConfigError, match="boolean"):
        load_settings(env_file=env, use_os_environ=False)


def test_provider_prerequisites(tmp_path):
    with pytest.raises(ConfigError, match="ABBY_API_KEY"):
        make_settings(tmp_path, vision_provider="abby").require_provider_ready()
    with pytest.raises(ConfigError, match="ABBY_MODEL"):
        make_settings(tmp_path, vision_provider="abby", abby_api_key="k" * 20).require_provider_ready()
    with pytest.raises(ConfigError, match="EXTERNAL"):
        make_settings(tmp_path, vision_provider="gemini", gemini_api_key="k" * 20,
                      gemini_model="some-model").require_provider_ready()
    make_settings(tmp_path, vision_provider="gemini", gemini_api_key="k" * 20, gemini_model="m",
                  allow_external_image_processing=True).require_provider_ready()


def test_secrets_redacted(tmp_path):
    s = make_settings(tmp_path, abby_api_key="supersecretkey123")
    d = s.safe_dict()
    assert "supersecretkey123" not in str(d) and d["abby_api_key"] == "***set***"
    assert "supersecretkey123" not in repr(s)
    from panelsight.utils.logging_setup import redact_text
    assert "supersecretkey123" not in redact_text("Authorization: Bearer supersecretkey123", s.secrets())
