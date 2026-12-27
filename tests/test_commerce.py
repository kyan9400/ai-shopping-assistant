"""Подписи, согласие покупателя и реакция на отказ получателя."""

import time
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from apps.api.commerce import Contact, Query, graphql
from apps.worker.delivery import send
from packages.core.commerce import Connection, authentic, sign


def test_signature() -> None:
    key = "x" * 32
    stamp = str(int(time.time()))
    raw = b'{"price":100}'
    signature = sign(key, stamp, raw)
    assert authentic(key, stamp, raw, signature)
    assert not authentic(key, stamp, raw + b" ", signature)
    old = str(int(stamp) - 310)
    assert not authentic(key, old, raw, sign(key, old, raw))


@pytest.mark.parametrize("consent", [False, 1, "true", None])
def test_consent(consent: object) -> None:
    with pytest.raises(ValidationError):
        Contact.model_validate({"topic": "selection", "consent": consent})


@pytest.mark.parametrize(
    "query",
    [
        "{__schema{types{name}}}",
        '{compare(skus:["А01"]){sku} compare(skus:["А02"]){sku}}',
        '{search(input:{query:"a"}){password}}',
    ],
)
def test_query(query: str) -> None:
    assert graphql(Query(query=query), {})["errors"]


@pytest.mark.parametrize(
    ("code", "retry"), [(429, True), (503, True), (302, False), (400, False), (200, False)]
)
def test_retry(monkeypatch: pytest.MonkeyPatch, code: int, retry: bool) -> None:
    cfg = Connection(
        host="test.example",
        origin="https://test.example",
        crm="https://test.example/crm",
        cart="https://test.example/cart",
        access="a" * 32,
        inbound="b" * 32,
        outbound="c" * 32,
    )

    def reply(*args: object, **kwargs: object) -> httpx.Response:
        return httpx.Response(
            code, json={"id": str(uuid4()), "status": "accepted", "reference": "test"}
        )

    monkeypatch.setattr(httpx.Client, "post", reply)
    job = {
        "id": uuid4(),
        "kind": "crm",
        "subject": uuid4(),
        "store_id": uuid4(),
        "session_id": uuid4(),
        "payload": {"consent": True, "topic": "selection"},
    }
    _, ref, again = send(job, cfg)
    assert ref is None and again is retry
