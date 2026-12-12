"""Secret encryption at rest, keyed by MASTER_ENCRYPTION_KEY.

Same scheme as User.set_api_key / get_api_key: a per-secret random salt, PBKDF2-SHA256
(100k iterations) to derive a Fernet key from the master key, both stored base64.
"""
import base64
import os

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


def _fernet(master_key: str, salt: bytes) -> Fernet:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=100000)
    return Fernet(base64.urlsafe_b64encode(kdf.derive(master_key.encode())))


def encrypt_secret(plaintext: str, master_key: str) -> tuple[str, str]:
    """Return (ciphertext, salt), both base64 strings."""
    salt = os.urandom(16)
    token = _fernet(master_key, salt).encrypt(plaintext.encode())
    return base64.b64encode(token).decode(), base64.b64encode(salt).decode()


def decrypt_secret(ciphertext: str, salt: str, master_key: str) -> str:
    """Raises cryptography.fernet.InvalidToken if the master key or data don't match."""
    token = base64.b64decode(ciphertext.encode())
    return _fernet(master_key, base64.b64decode(salt.encode())).decrypt(token).decode()
