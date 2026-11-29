import pytest

from app import create_app
from config import ProductionConfig, _normalize_database_url


def test_database_url_normalization():
    assert _normalize_database_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert _normalize_database_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert _normalize_database_url("postgresql+psycopg://u:p@h/db") == "postgresql+psycopg://u:p@h/db"


def test_production_config_requires_strong_secret_and_non_sqlite_db(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "dev-secret-key-change-me")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        ProductionConfig()

    monkeypatch.setenv("SECRET_KEY", "super-strong-prod-secret-999")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///instance/exampro.db")
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        ProductionConfig()


def test_production_config_settings(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "super-strong-prod-secret-999")
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@neon.tech/exampro?sslmode=require")
    cfg = ProductionConfig()
    assert cfg.DEBUG is False
    assert cfg.TESTING is False
    assert cfg.SESSION_COOKIE_SECURE is True
    assert cfg.WTF_CSRF_ENABLED is True
    assert cfg.SQLALCHEMY_DATABASE_URI == "postgresql+psycopg://user:pass@neon.tech/exampro?sslmode=require"
    assert cfg.SECRET_KEY == "super-strong-prod-secret-999"


def test_vercel_entrypoint_imports_app():
    import index

    assert index.app is not None
    assert hasattr(index.app, "url_map")
