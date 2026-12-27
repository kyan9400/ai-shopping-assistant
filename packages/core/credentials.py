"""Общие правила для паролей кабинета."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from email_validator import validate_email

hasher = PasswordHasher(time_cost=3, memory_cost=24576, parallelism=1)


def normalize(email: str) -> str:
    return validate_email(
        email.strip(), check_deliverability=False, test_environment=True
    ).normalized.lower()


def password_hash(password: str) -> str:
    if not 15 <= len(password) <= 128 or not password.strip():
        raise ValueError("Нужно от 15 до 128 символов.")
    return hasher.hash(password)


def matches(digest: str, password: str) -> bool:
    try:
        return hasher.verify(digest, password)
    except (VerificationError, InvalidHashError):
        return False
