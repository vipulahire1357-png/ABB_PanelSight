import pytest

from inspection_engine.config import CAPABILITIES, Settings, load_settings
from inspection_engine.exceptions import ConfigError


def test_defaults_without_api_key(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = load_settings(environ={})
    assert s.model == "gemini-3.8-flash"
    assert s.endpoint == "https://api.abby.abb.com/api/v1/chat/completions"
    assert s.json_mode is True and s.verify_ssl is True and s.max_concurrency == 3
    assert s.strict_schema is False and s.reasoning_effort is None
    assert not s.has_api_key()
    with pytest.raises(ConfigError):
        s.require_api_key()


def test_env_file_and_precedence(tmp_path):
    env = tmp_path / ".env"
    env.write_text("ABBY_API_KEY=file-key-abcdef\nABBY_MAX_CONCURRENCY=5\nABBY_JSON_MODE=false\nMAX_LONG_SIDE=1600\n")
    s = load_settings(env, environ={"ABBY_MAX_CONCURRENCY": "2"})
    assert s.require_api_key() == "file-key-abcdef"
    assert s.max_concurrency == 2  # process env wins over .env
    assert s.json_mode is False and s.max_long_side == 1600
    assert env.read_text().startswith("ABBY_API_KEY=file-key")  # .env never modified


def test_empty_values_are_unset(tmp_path):
    env = tmp_path / ".env"
    env.write_text("ABBY_API_KEY=\nABBY_REASONING_EFFORT=\nABBY_CA_BUNDLE=\n")
    s = load_settings(env, environ={})
    assert not s.has_api_key() and s.reasoning_effort is None and s.ca_bundle is None


def test_invalid_values_raise_config_error_without_secret(tmp_path):
    env = tmp_path / ".env"
    env.write_text("ABBY_API_KEY=super-secret-value\nABBY_BASE_URL=http://insecure\nABBY_MAX_RETRIES=abc\n")
    with pytest.raises(ConfigError) as exc:
        load_settings(env, environ={})
    assert "ABBY_BASE_URL" in str(exc.value) and "super-secret-value" not in str(exc.value)


def test_placeholder_key_rejected():
    with pytest.raises(ConfigError):
        Settings(api_key="api_key_here").require_api_key()


def test_redacted_hides_key():
    s = Settings(api_key="hidden-key-123456")
    assert "hidden-key-123456" not in str(s.redacted())
    assert "hidden-key-123456" not in repr(s)


def test_ca_bundle_missing(tmp_path):
    s = Settings(ca_bundle=tmp_path / "missing.pem")
    with pytest.raises(ConfigError):
        s.tls_verify()
    assert Settings().tls_verify() is True


def test_capabilities_documented():
    assert "strict_json_schema" in CAPABILITIES and "unverified" in CAPABILITIES["strict_json_schema"]
