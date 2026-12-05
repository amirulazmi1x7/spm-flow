"""Password hashing (argon2id with argon2-cffi's defaults). Used by sign-in and the demo seed.

One module, so the seed's hashes and real sign-in always agree.
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()

# Stored for accounts that must not sign in with a password (e.g. demo accounts
# on a machine without DEMO_PASSWORD). Not a valid argon2 hash, so it never verifies.
NO_PASSWORD = "!no-password"  # noqa: S105


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
