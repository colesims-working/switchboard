"""Fernet symmetric encryption for API keys."""

from cryptography.fernet import Fernet


def encrypt_api_key(key: str, fernet: Fernet) -> str:
    """Encrypt an API key, returning a URL-safe base64 string."""
    return fernet.encrypt(key.encode()).decode()


def decrypt_api_key(encrypted: str, fernet: Fernet) -> str:
    """Decrypt an API key. Raises InvalidToken if the key or ciphertext is wrong."""
    return fernet.decrypt(encrypted.encode()).decode()


def redact_api_key(key: str) -> str:
    """Return a redacted version of an API key for display: first 4 + last 4 chars."""
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}...{key[-4:]}"
