"""Проверки разбора запроса и совместимости кодировщиков."""

import json
import math
from io import BytesIO
from typing import Any
from urllib.request import Request

import pytest
from fastapi import HTTPException

from apps.api.ranking import Search, interpret
from packages.core import runtime


@pytest.mark.parametrize(
    "text",
    [
        "Ноутбук до 120 000 рублей от 32 ГБ до 1,6 кг",
        "для работы 32 gb under 120000 rub 1.6 kg",
        "до 120 тыс. ₽, 32 ГБ, 1600 г",
    ],
)
def test_query(text: str) -> None:
    parsed = interpret(Search(query=text))
    assert (parsed.min_ram_gb, parsed.max_price_minor, parsed.max_weight_g) == (32, 12000000, 1600)


def test_stricter() -> None:
    parsed = interpret(
        Search(query="легкий до 120000 ₽ и 16 ГБ", min_ram_gb=32, max_price_minor=11000000)
    )
    assert parsed.min_ram_gb == 32 and parsed.max_price_minor == 11000000
    assert parsed.priority == "light" and parsed.max_weight_g is None


def test_clarify() -> None:
    with pytest.raises(HTTPException) as exc:
        interpret(Search(query="для учебы до 120"))
    assert exc.value.status_code == 422


def test_sku() -> None:
    assert interpret(Search(query="А02")).max_price_minor is None


@pytest.mark.parametrize(("model", "size"), [(runtime.MODEL, 384), (runtime.MULTI, 1024)])
def test_requested_model(monkeypatch: pytest.MonkeyPatch, model: str, size: int) -> None:
    def respond(req: Request, **kwargs: Any) -> BytesIO:
        assert isinstance(req.data, bytes)
        assert json.loads(req.data)["model"] == model
        return BytesIO(json.dumps({"embeddings": [[0.5] * size]}).encode())

    monkeypatch.setattr(runtime, "urlopen", respond)
    embedding = runtime.vector("Лёгкий ноутбук", model)
    assert len(embedding) == 384
    if model == runtime.MULTI:
        assert math.isclose(math.hypot(*embedding), 1)


def test_dimension(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime, "urlopen", lambda *a, **kw: BytesIO(b'{"embeddings":[[1,2]]}'))
    with pytest.raises(ValueError):
        runtime.vector("Лёгкий ноутбук", runtime.MULTI)


def test_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    from threading import Event

    from apps.api import ranking

    finish = Event()

    def delayed(query: str, model: str) -> list[float]:
        finish.wait(timeout=2)
        return [1.0]

    monkeypatch.setattr(ranking, "vector", delayed)
    try:
        with pytest.raises(TimeoutError):
            ranking.query_vector("ноутбук", runtime.MULTI, deadline=0.01)
    finally:
        finish.set()


def test_synonyms() -> None:
    from apps.api.ranking import keywords

    assert "разработка" in keywords("ноутбук для программирования")
    assert keywords("software development") == "software development"
