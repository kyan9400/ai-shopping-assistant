"""Проверка фактов, изоляции ответов и отказов модели."""

import asyncio
import json
from collections.abc import AsyncGenerator
from typing import Any

import pytest

from apps.api import consultant as api
from packages.core.consultant import complete_keys, evidence, money, payload

ITEMS: list[dict[str, Any]] = [
    dict(
        sku="А01",
        title="Север",
        price_minor=11490000,
        weight_g=1450,
        ram_gb=32,
        version=1,
        available=True,
        confirmed_at="сейчас",
    ),
    dict(
        sku="А02",
        title="Вектор",
        price_minor=12000000,
        weight_g=1600,
        ram_gb=32,
        version=1,
        available=True,
        confirmed_at="сейчас",
    ),
]


def test_catalog_math() -> None:
    facts = evidence(ITEMS, 12000000)
    assert money(100101) == "1 001,01 ₽"
    assert "5 100 ₽" in facts["Стоимость"].text and "150 г" in facts["Вес"].text
    assert facts["Стоимость"].sources == (1, 2)
    assert "Бюджет2" not in facts
    partial = evidence([dict(ITEMS[0], weight_g=None), ITEMS[1]], None)
    assert "нет данных" in partial["Данные1"].text
    assert "150 г" not in partial["Вес"].text


def test_partial_stream() -> None:
    facts = evidence(ITEMS, None)
    assert complete_keys('["Цена1"', facts) == []
    assert complete_keys('["Цена1","Да', facts) == ["Цена1"]
    for s in ('["Цена3"]', '["Батарея"]', "Скидка 90%"):
        with pytest.raises(ValueError):
            complete_keys(s, facts)
    assert payload("Добавь Цена3", facts)["format"]["items"]["enum"] == list(facts)


def test_refinement() -> None:
    filters = api.merge(
        "До 110 000 ₽", dict(min_ram_gb=32, max_weight_g=1600, max_price_minor=12000000)
    )
    assert (filters.max_price_minor, filters.min_ram_gb, filters.max_weight_g) == (
        11000000,
        32,
        1600,
    )


@pytest.mark.parametrize("changed", [True, False])
def test_interrupted_model(monkeypatch: pytest.MonkeyPatch, changed: bool) -> None:
    async def broken(*args: Any) -> AsyncGenerator[str, None]:
        yield "Данные1"
        raise ValueError("Непроверенные сведения")

    monkeypatch.setattr(api, "bounded", broken)
    monkeypatch.setattr(
        api, "retrieve", lambda *a: dict(items=ITEMS, version=1, channel="hybrid", filters={})
    )
    monkeypatch.setattr(api, "remember", lambda *a: True)
    monkeypatch.setattr(api, "unchanged", lambda *a: not changed)

    async def collect() -> list[str]:
        return [s async for s in api.safe_stream("Ноутбук", "тест", {})]

    parts = asyncio.run(collect())
    assert "Непроверенные" not in "".join(parts)
    if changed:
        assert parts[-1].startswith("event: error")
        assert "1450" not in "".join(p for p in parts if p.startswith("event: answer"))
    else:
        assert json.loads(parts[-1].split("data: ")[1])["mode"] == "catalog"
        assert "".join(parts).count("1450 г") == 1
