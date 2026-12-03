import json

import pytest

from app.config import Settings

LONG = "k" * 40


def base_env(keys) -> dict:
    return {"DATABASE_URL": "postgresql+asyncpg://u@h/p16_test", "AUTH_KEYS": json.dumps(keys)}


def test_from_env_builds_principals(monkeypatch):
    env = base_env({LONG: {"tenant_id": "t1", "caller_id": "c1", "role": "reader"}})
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    settings = Settings.from_env()
    assert settings.auth_keys[LONG].role == "reader"
    assert settings.embedding_provider == "fixture"


@pytest.mark.parametrize(
    "keys", [{}, {"short": {"tenant_id": "t", "caller_id": "c", "role": "reader"}}]
)
def test_from_env_rejects_empty_or_short_keys(monkeypatch, keys):
    for key, value in base_env(keys).items():
        monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        Settings.from_env()


def test_from_env_rejects_placeholder_keys(monkeypatch):
    placeholder = "replace-" + "x" * 40
    for key, value in base_env(
        {placeholder: {"tenant_id": "t", "caller_id": "c", "role": "reader"}}
    ).items():
        monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        Settings.from_env()
