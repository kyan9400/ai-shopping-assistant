"""Проверки правил доступа и ошибок без подключения к сети."""

import json
from pathlib import Path
from typing import NoReturn
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from apps.api import main
from packages.core.runtime import vector

client = TestClient(main.app)
url = "/api/v1/search"
event = json.loads(Path("contracts/event.json").read_text("utf8"))


@pytest.fixture(autouse=True)
def secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "secret", lambda name: name)


def test_live() -> None:
    assert client.get("/live").status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"query": "  "},
        {"query": "a", "min_ram_gb": True},
        {"query": "a", "max_price_minor": 0},
        {"query": "a", "store_id": "чужой"},
        {"query": "a", "max_weight_g": -1},
        {"query": "a", "max_weight_g": 2**31},
        {"query": "a", "min_ram_gb": 2**31},
        {"query": "a", "max_price_minor": 2**63},
        {"query": "a" * 501},
    ],
)
def test_invalid(body: dict[str, object]) -> None:
    res = client.post(url, json=body)
    assert res.status_code == 422
    assert set(res.json()) == {"code", "message", "trace_id"}


def test_missing_token() -> None:
    assert client.post(url, json={"query": "ноутбук"}).status_code == 401


def test_other_role() -> None:
    assert (
        client.post(
            "/api/v1/events", json=event, headers={"Authorization": "Bearer token"}
        ).status_code
        == 401
    )


def test_other_store() -> None:
    assert (
        client.post(
            "/api/v1/events",
            json=event | {"store_id": str(uuid4())},
            headers={"Authorization": "Bearer connector"},
        ).status_code
        == 403
    )


def test_private_text() -> None:
    assert client.post("/api/v1/events", json=event | {"text": "тест"}).status_code == 422


def test_outage(monkeypatch: pytest.MonkeyPatch) -> None:
    def offline(role: str) -> NoReturn:
        raise psycopg.OperationalError("закрытые сведения")

    monkeypatch.setattr(main, "connect", offline)
    res = client.post(url, json={"query": "ноутбук"}, headers={"Authorization": "Bearer token"})
    assert res.status_code == 503 and "закрытые сведения" not in res.text


def test_vector() -> None:
    assert len(vector("ноутбук", "fixture")) == 384
    with pytest.raises(ValueError):
        vector("ноутбук", "неизвестно")
