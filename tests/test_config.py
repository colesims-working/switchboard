"""Tests for config.py: .env loading, Fernet key auto-gen, feature flags."""

import os

from cryptography.fernet import Fernet

from backend.config import Features, get_settings


class TestSettings:
    def test_defaults(self) -> None:
        settings = get_settings()
        assert settings.app_name == "Switchboard"
        assert settings.demo_mode is False
        assert settings.test_mode is True  # Set by conftest
        assert settings.auth_enabled is False
        assert settings.port == 9000
        assert settings.default_token_budget == 100_000

    def test_encryption_key_auto_generated(self) -> None:
        settings = get_settings()
        assert settings.encryption_key != ""
        # Should be valid Fernet key
        fernet = Fernet(settings.encryption_key.encode())
        plaintext = b"test secret"
        encrypted = fernet.encrypt(plaintext)
        assert fernet.decrypt(encrypted) == plaintext

    def test_fernet_round_trip(self) -> None:
        settings = get_settings()
        fernet = settings.get_fernet()
        secret = b"sk-my-api-key-12345"
        encrypted = fernet.encrypt(secret)
        assert encrypted != secret
        assert fernet.decrypt(encrypted) == secret

    def test_encryption_key_from_env(self, monkeypatch: object) -> None:
        key = Fernet.generate_key().decode()
        os.environ["ENCRYPTION_KEY"] = key
        try:
            settings = get_settings()
            assert settings.encryption_key == key
        finally:
            del os.environ["ENCRYPTION_KEY"]

    def test_cors_origins_default(self) -> None:
        settings = get_settings()
        assert "http://localhost:3001" in settings.cors_origins
        assert "http://localhost:5173" in settings.cors_origins

    def test_database_url_default(self) -> None:
        settings = get_settings()
        assert "switchboard.db" in settings.database_url


class TestFeatureFlags:
    def test_defaults(self) -> None:
        features = Features()
        assert features.enable_spontaneous is True
        assert features.enable_auto_mode is False
        assert features.enable_council_mode is False
        assert features.enable_teams is False

    def test_feature_flags_on_settings(self) -> None:
        settings = get_settings()
        assert settings.features.enable_spontaneous is True
        assert settings.features.enable_auto_mode is False


class TestDemoMode:
    def test_demo_mode_from_env(self, monkeypatch: object) -> None:
        os.environ["DEMO_MODE"] = "true"
        try:
            settings = get_settings()
            assert settings.demo_mode is True
        finally:
            os.environ["DEMO_MODE"] = "false"

    def test_test_mode_from_env(self) -> None:
        # TEST_MODE=true is set by conftest
        settings = get_settings()
        assert settings.test_mode is True
