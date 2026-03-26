"""Tests for Fernet encryption/decryption of API keys."""

import pytest
from cryptography.fernet import Fernet, InvalidToken

from backend.endpoints.encryption import decrypt_api_key, encrypt_api_key, redact_api_key


@pytest.fixture
def fernet() -> Fernet:
    return Fernet(Fernet.generate_key())


class TestEncryptDecrypt:
    def test_round_trip(self, fernet: Fernet) -> None:
        key = "sk-abc123456789xyz"
        encrypted = encrypt_api_key(key, fernet)
        assert encrypted != key
        assert decrypt_api_key(encrypted, fernet) == key

    def test_different_keys_produce_different_ciphertext(self, fernet: Fernet) -> None:
        key = "sk-test-key"
        enc1 = encrypt_api_key(key, fernet)
        enc2 = encrypt_api_key(key, fernet)
        # Fernet uses a random IV, so encryptions differ
        assert enc1 != enc2
        # But both decrypt to the same value
        assert decrypt_api_key(enc1, fernet) == key
        assert decrypt_api_key(enc2, fernet) == key

    def test_wrong_fernet_key_fails(self, fernet: Fernet) -> None:
        encrypted = encrypt_api_key("sk-secret", fernet)
        wrong_fernet = Fernet(Fernet.generate_key())
        with pytest.raises(InvalidToken):
            decrypt_api_key(encrypted, wrong_fernet)

    def test_empty_key_round_trip(self, fernet: Fernet) -> None:
        encrypted = encrypt_api_key("", fernet)
        assert decrypt_api_key(encrypted, fernet) == ""


class TestRedact:
    def test_long_key(self) -> None:
        assert redact_api_key("sk-abcdef123456") == "sk-a...3456"

    def test_short_key(self) -> None:
        assert redact_api_key("short") == "****"

    def test_exactly_eight(self) -> None:
        assert redact_api_key("12345678") == "****"

    def test_nine_chars(self) -> None:
        assert redact_api_key("123456789") == "1234...6789"
