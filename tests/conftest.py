"""Shared test fixtures."""

import pytest


@pytest.fixture(autouse=True)
def _test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Set test environment variables."""
    monkeypatch.setenv("TEST_MODE", "true")
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("AUTH_ENABLED", "false")
    # Clear any cached encryption key so each test can auto-generate
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
