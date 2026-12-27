"""Проверки правил кабинета без сети."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from apps.api.main import app
from apps.api.office import Membership, NewStore, Offer
from packages.core.credentials import matches, normalize, password_hash

client = TestClient(app)
url = "/api/v1/office"


def test_credentials() -> None:
    assert normalize("  User@shop.test ") == "user@shop.test"
    with pytest.raises(ValueError):
        password_hash("короткий")
    value = str(uuid4())
    hashed = password_hash(value)
    assert hashed.startswith("$argon2id$") and matches(hashed, value)
    assert not matches(hashed, value + "1")


@pytest.mark.parametrize(
    "host",
    ["example", "a..example", "https://shop.example", "bad.example/path", "bad@shop.example"],
)
def test_domain(host: str) -> None:
    with pytest.raises(ValidationError):
        NewStore(name="Магазин", region="Москва", host=host)


def test_extra_role() -> None:
    with pytest.raises(ValidationError):
        Membership.model_validate({"email": "a@shop.test", "permission": "admin"})
    with pytest.raises(ValidationError):
        Offer.model_validate(
            {"price_minor": True, "stock": 1, "confirmed_at": "2026-01-01T10:00:00Z"}
        )


def test_login_form() -> None:
    page = client.get("/")
    assert "Кабинет магазина" in page.text
    assert "no-store" in page.headers["cache-control"]
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert client.post(url + "/logout").status_code == 403
    response = client.post(
        url + "/login", headers={"X-Shop-Request": "1"}, json={"password": "закрыто"}
    )
    assert response.status_code == 422 and "закрыто" not in response.text
