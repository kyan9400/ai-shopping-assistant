"""Контекст отдельного диалога и запись только завершённого ответа."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from apps.api import dialogs
from apps.api.consultant import event, merge


def test_memory() -> None:
    p = dialogs.Profile(name="Анна", max_price_minor=12000000, min_ram_gb=32)
    profile: dict[str, Any] = {
        "profile": p.model_dump(),
        "favorites": ["А01", "А02", "А03", "А04", "А05", "А06"],
    }
    initial = dialogs.memory(profile, [])
    assert not initial["favorites"]
    assert merge("Ноутбук", initial["filters"]).max_price_minor == 12000000
    profile["profile"]["use_favorites"] = True
    last = {
        "kind": "bot",
        "products": {
            "filters": {"max_price_minor": 11000000},
            "items": [{"sku": "А01", "price_minor": 100}],
            "version": 2,
        },
    }
    state = dialogs.memory(profile, [last, {"kind": "operator", "text": "Скидка 90 %"}])
    assert len(state["favorites"]) == 5
    assert state["version"] == 2 and state["refs"] == [{"sku": "А01", "price_minor": 100}]
    assert state["filters"]["max_price_minor"] == 11000000
    assert dialogs.memory(profile, [])["filters"]["max_price_minor"] == 12000000
    assert "Скидка" not in str(state)


@pytest.mark.parametrize(
    "data",
    [
        {"name": " "},
        {"name": "А", "max_price_minor": -1},
        {"name": "Б", "customer": "чужой"},
        {"name": "В", "use_favorites": "да"},
    ],
)
def test_invalid_profile(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        dialogs.Profile(**data)


@pytest.mark.parametrize("mode", ["normal", "conflict", "error"])
def test_finish(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    saved = []

    async def source(*args: Any) -> AsyncIterator[str]:
        yield event("products", items=[], version=1, filters={})
        if mode == "error":
            yield event("error", text="Нет связи")
            return
        yield event("notice", text="Нет товаров")
        yield event("done", mode="empty")

    def persist(*args: Any) -> None:
        if mode == "conflict":
            raise HTTPException(409, "Конфликт версий")
        saved.append(args[-1])

    monkeypatch.setattr(dialogs, "safe_stream", source)
    monkeypatch.setattr(dialogs, "persist", persist)

    async def collect() -> list[str]:
        data = dialogs.Message(text="Подбор", revision=2)
        return [s async for s in dialogs.generate("тест", uuid4(), data, {})]

    result = asyncio.run(collect())
    if mode == "normal":
        end = json.loads(result[-1].split("data: ")[1])
        assert end["revision"] == 3 and end["id"] == saved[0]["id"]
        assert saved[0]["answers"] == [{"text": "Нет товаров"}]
    else:
        assert not saved and result[-1].startswith("event: error")
