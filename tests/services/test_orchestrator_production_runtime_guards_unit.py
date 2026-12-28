"""Regression tests for Phase 0 production runtime-default guards.

Full Whole-App Remediation Plan (2026-07-05), Phase 0: OBJECT_STORAGE_*_KEY must not silently resolve to insecure defaults in
production.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

from orchestrator.settings import load_settings


def _base_env(monkeypatch) -> None:
    # Production requires at least one orchestrator key to be set. Also pin
    # every other Phase 0 production guard to its passing value so each test
    # below only exercises the one guard it's named for, regardless of
    # whatever OBJECT_STORAGE_* happen to already be
    # set to in the ambient environment this test runs in.
    monkeypatch.setenv("ORCHESTRATOR_ADMIN_API_KEY", "admin-key-with-entropy-1234")
    monkeypatch.setenv("APPROVAL_HMAC_SECRET", "a-real-production-seal")
    monkeypatch.setenv("RENDER_WORKER_API_KEY", "a-real-production-worker-key")
    monkeypatch.setenv("POSTGRES_URL", "postgresql://studio_app:its-own-value@postgres:5432/ulr")
    monkeypatch.setenv("OBJECT_STORAGE_ACCESS_KEY", "a-real-production-access-key")
    monkeypatch.setenv("OBJECT_STORAGE_SECRET_KEY", "a-real-production-secret")


def test_default_minio_credentials_in_development_ok(monkeypatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("OBJECT_STORAGE_ACCESS_KEY", "minioadmin")
    monkeypatch.setenv("OBJECT_STORAGE_SECRET_KEY", "minioadmin123")
    settings = load_settings()
    assert settings.object_storage_access_key == "minioadmin"
    assert settings.object_storage_secret_key == "minioadmin123"


def test_default_minio_access_key_in_production_raises(monkeypatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("OBJECT_STORAGE_ACCESS_KEY", "minioadmin")
    monkeypatch.setenv("OBJECT_STORAGE_SECRET_KEY", "a-real-production-secret")
    try:
        load_settings()
    except RuntimeError as exc:
        assert "default" in str(exc)
    else:
        raise AssertionError("expected RuntimeError for default MinIO access key in production")


def test_default_minio_secret_key_in_production_raises(monkeypatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("OBJECT_STORAGE_ACCESS_KEY", "a-real-production-access-key")
    monkeypatch.setenv("OBJECT_STORAGE_SECRET_KEY", "minioadmin123")
    try:
        load_settings()
    except RuntimeError as exc:
        assert "default" in str(exc)
    else:
        raise AssertionError("expected RuntimeError for default MinIO secret key in production")


def test_real_minio_credentials_in_production_ok(monkeypatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("OBJECT_STORAGE_ACCESS_KEY", "a-real-production-access-key")
    monkeypatch.setenv("OBJECT_STORAGE_SECRET_KEY", "a-real-production-secret")
    settings = load_settings()
    assert settings.object_storage_access_key == "a-real-production-access-key"
    assert settings.object_storage_secret_key == "a-real-production-secret"


def test_current_object_store_dev_credentials_in_production_raise(monkeypatch) -> None:
    """The post-MinIO dev defaults are refused exactly like the old ones were."""
    _base_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("OBJECT_STORAGE_ACCESS_KEY", "factory-object-store")
    monkeypatch.setenv("OBJECT_STORAGE_SECRET_KEY", "a-real-production-secret")
    with pytest.raises(RuntimeError, match="default"):
        load_settings()


def test_change_me_object_store_secret_in_production_raises(monkeypatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("OBJECT_STORAGE_ACCESS_KEY", "a-real-production-access-key")
    monkeypatch.setenv("OBJECT_STORAGE_SECRET_KEY", "CHANGE_ME_rotate_before_deploy")
    with pytest.raises(RuntimeError, match="default"):
        load_settings()
