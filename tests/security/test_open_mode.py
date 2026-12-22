"""Password-free mode (AUTH_MODE=open): no login, every request gets OPEN_ACCESS_ROLE."""
import pytest

from app import config
from app.services import auth


@pytest.fixture
def open_mode(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "open")
    monkeypatch.setenv("OPEN_ACCESS_ROLE", "admin")
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


def test_open_mode_grants_role_without_token(open_mode):
    u = auth.current_user(request=None, authorization=None, stream_token=None)
    assert u["role"] == "admin"
    assert auth.require("admin")(user=u)["role"] == "admin"


def test_open_mode_ignores_stale_token(open_mode):
    u = auth.current_user(request=None, authorization="Bearer stale.token", stream_token="also.stale")
    assert u["role"] == "admin"


def test_open_mode_login_needs_no_password(open_mode):
    r = auth.login("anyone", "")
    assert r["role"] == "admin" and r["access_token"]


def test_open_mode_production_starts_without_passwords(monkeypatch, open_mode):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("DEMO_USERS", raising=False)
    s = config.Settings()
    assert s.auth_mode == "open" and s.secret_key


def test_invalid_mode_and_role_rejected(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "maybe")
    with pytest.raises(RuntimeError):
        config.Settings()
    monkeypatch.setenv("AUTH_MODE", "open")
    monkeypatch.setenv("OPEN_ACCESS_ROLE", "root")
    with pytest.raises(RuntimeError):
        config.Settings()
