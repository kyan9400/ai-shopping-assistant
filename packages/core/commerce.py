"""Контракты интеграции и проверка подписей исходных байтов JSON."""

import hashlib
import hmac
import json
import time
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.core.runtime import secret

ROOT = "/api/v1/commerce"
Data = dict[str, Any]


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_min_length=1)
    host: str
    origin: str
    cart: str
    crm: str
    access: str = Field(min_length=32)
    inbound: str = Field(min_length=32)
    outbound: str = Field(min_length=32)

    @field_validator("origin", "cart", "crm")
    @classmethod
    def endpoint(cls, v: str) -> str:
        u = urlsplit(v)
        if not u.hostname or u.username or u.password or u.fragment or u.query:
            raise ValueError("Некорректный адрес сервиса")
        if u.scheme != "https" and not (
            u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost", "merchant")
        ):
            raise ValueError("Требуется HTTPS")
        return v


@lru_cache
def settings() -> dict[UUID, Connection]:
    return {
        UUID(k): Connection.model_validate(v) for k, v in json.loads(secret("commerce")).items()
    }


def sign(key: str, stamp: str, raw: bytes) -> str:
    return "sha256=" + hmac.digest(key.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hex()


def authentic(key: str, stamp: str, raw: bytes, signature: str) -> bool:
    return bool(
        len(stamp) == 10
        and stamp.isascii()
        and stamp.isdigit()
        and abs(time.time() - int(stamp)) <= 300
        and hmac.compare_digest(sign(key, stamp, raw).encode(), signature.encode())
    )


class Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    status: Literal["accepted"]
    reference: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,100}$")
