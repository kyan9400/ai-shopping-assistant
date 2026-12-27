"""Сквозная проверка внешней витрины на локальном одноразовом стенде."""

import hashlib
import hmac
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

if not __debug__ or os.getenv("SHOP_TEST_OFFICE") != "1":
    raise SystemExit("Требуется одноразовый стенд и SHOP_TEST_OFFICE=1.")
site = "http://127.0.0.1:" + os.getenv("MERCHANT_PORT", "8095")
base = "http://127.0.0.1:" + os.getenv("SHOP_PORT", "8094") + "/api/v1/commerce/"
settings = json.loads(Path(".secrets/commerce").read_text("utf8"))
one, two = sorted(settings)
assert [settings[s]["host"] for s in (one, two)] == ["demo.example", "second.example"]


def flow(browser, width):
    p = browser.new_page(viewport={"width": width, "height": 920}, has_touch=width == 390)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.on("response", lambda r: print(r.status, r.url) if r.status >= 400 else None)
    p.goto(site)
    try:
        expect(p.locator("#catalog article").first).to_be_visible(timeout=12000)
        p.locator(".launch").press("Enter")
        expect(p.get_by_label("Вопрос")).to_be_focused()
        p.keyboard.press("Escape")
        expect(p.locator(".launch")).to_be_focused()
        p.locator(".launch").click()
        p.locator(".suggest").click()
        expect(p.locator(".items article").first).to_be_visible(timeout=20000)
        expect(p.locator("form button[aria-label=Отправить]")).to_be_enabled(timeout=30000)
        expect(p.locator(".answers")).to_contain_text("[1]")
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert p.locator(".body").evaluate("el=>el.scrollWidth<=el.clientWidth")
        if len(sys.argv) > 1:
            p.screenshot(path=str(Path(sys.argv[1]) / f"{width}-commerce.png"))
        p.locator(".compare").click()
        expect(p.locator("form button[aria-label=Отправить]")).to_be_enabled(timeout=30000)
        expect(p.locator(".answers")).to_contain_text("[1, 2]")
        btn = p.locator(".items button").first
        btn.click()
        expect(btn).to_have_text("В корзине", timeout=20000)
        p.locator("summary").click()
        expect(p.locator(".crm")).to_be_disabled()
        p.get_by_role("checkbox").check()
        p.locator(".crm").click()
        expect(p.locator(".crm")).to_have_text("Отправлено", timeout=20000)
        p.reload()
        expect(p.locator("#orders")).to_contain_text("Корзина · 1")
        p.locator("#orders").click()
        expect(p.locator("#tickets")).to_contain_text("Принято")
        assert not errors, errors
    except Exception:
        print(p.locator("body").inner_text()[:250], errors)
        if p.locator("section").count():
            print(p.locator("section").inner_text())
        raise
    p.close()
    print("Витрина, подбор, сравнение, корзина и CRM", width)


def seed_second():
    subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "db",
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "postgres",
            "-d",
            "shopping",
            "-c",
            f"INSERT INTO shop.stores(store_id,host,region) VALUES('{two}','second.example','Москва') ON CONFLICT DO NOTHING",
        ],
        check=True,
    )
    subprocess.run(
        [
            "docker",
            "compose",
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "migrate",
            "python",
            "-m",
            "database.seed",
            "--store",
            two,
        ],
        check=True,
    )


def contracts(http):
    def call(path, token="", payload=None, status=200, store=one, **extra):
        headers = {"Authorization": "Bearer " + token, **extra}
        res = http.fetch(
            base + store + "/" + path,
            method="POST" if payload is not None else "GET",
            data=payload,
            headers=headers,
        )
        assert res.status == status, (path, res.status, res.text()[:150])
        return res.json()

    def session(store):
        return call("sessions", settings[store]["access"], {"subject": str(uuid4())}, 201, store)[
            "token"
        ]

    # Получатель отвечает тем же номером при потере первого подтверждения.
    event_id = str(uuid4())
    hook = {
        "id": event_id,
        "store_id": one,
        "kind": "crm",
        "session_id": str(uuid4()),
        "subject": str(uuid4()),
        "payload": {"consent": True, "topic": "selection"},
    }

    def deliver(status):
        stamp = str(int(time.time()))
        raw = json.dumps(hook).encode()
        digest = hmac.digest(
            settings[one]["outbound"].encode(), stamp.encode() + b"." + raw, hashlib.sha256
        ).hex()
        res = http.post(
            site + "/hooks/crm",
            data=raw,
            headers={
                "X-Shop-Time": stamp,
                "X-Shop-Signature": "sha256=" + digest,
                "Idempotency-Key": event_id,
            },
        )
        assert res.status == status
        return res.json()

    assert deliver(200) == deliver(200)
    hook["payload"]["topic"] = "delivery"
    deliver(409)
    a = session(one)
    b = session(two)
    call("search", a, {"query": "ноутбук"}, 401, two)
    call("sessions", a, {"subject": str(uuid4())}, 401)
    assert (
        http.post(base + one + "/search", headers={"Origin": "https://other.example"}).status == 403
    )
    rows = call("search", a, {"query": "ноутбук"})["items"]
    skus = [x["sku"] for x in rows[:2]]
    product = {k: rows[0][k] for k in ("price_minor", "version", "sku")}
    call("check", a, product)
    call("compare", a, {"skus": skus})
    q = {
        "query": "query Pair($s:[ID!]!){compare(skus:$s){sku priceMinor}}",
        "variables": {"s": skus},
    }
    assert call("graphql", a, q)["data"]["compare"][0]["priceMinor"] == str(product["price_minor"])
    assert call("graphql", a, {"query": "{bad}"})["errors"]

    def webhook(event, status=200, bad=False):
        raw = json.dumps(event).encode()
        stamp = str(int(time.time()))
        key = settings[two]["inbound"].encode()
        sig = hmac.digest(key, stamp.encode() + b"." + raw, hashlib.sha256).hex()
        return call(
            "webhooks/offers",
            b,
            raw,
            status,
            two,
            **{"X-Shop-Time": stamp, "X-Shop-Signature": "bad" if bad else "sha256=" + sig},
        )

    event = {
        "kind": "offer.updated",
        "store_id": two,
        "sku": skus[0],
        "stock": 3,
        "price_minor": product["price_minor"] + 13,
        "event_id": str(uuid4()),
        "confirmed_at": datetime.now(timezone.utc).isoformat(),
    }
    webhook(event, 401, True)
    assert webhook(event)["result"] == "applied"
    assert webhook(event)["result"] == "duplicate"
    webhook({**event, "stock": 0}, 409)
    assert (
        webhook({**event, "event_id": str(uuid4()), "confirmed_at": "2020-01-01T10:00:00Z"})[
            "result"
        ]
        == "stale"
    )
    assert call("graphql", b, q, 200, two)["data"]["compare"][0]["priceMinor"] == str(
        event["price_minor"]
    )
    call("check", a, product)
    other = call("compare", b, {"skus": skus}, 200, two)["items"][0]
    call(
        "cart",
        b,
        {**product, "version": other["version"]},
        409,
        two,
        **{"Idempotency-Key": str(uuid4())},
    )
    key = {"Idempotency-Key": str(uuid4())}
    call("crm", a, {"consent": False, "topic": "selection"}, 422, **key)
    call("crm", a, {"consent": 1, "topic": "selection"}, 422, **key)
    op = call("cart", a, product, 202, **key)["id"]
    assert call("cart", a, product, 202, **key)["id"] == op
    call("cart", a, {**product, "quantity": 2}, 409, **key)
    path = "operations/" + op
    call(path, session(one), status=404)
    for _ in range(25):
        result = call(path, a)
        if result["state"] in ("done", "failed"):
            break
        time.sleep(1)
    assert result["state"] == "done", result
    assert call("cart", a, product, 202, **key)["remote_id"] == result["remote_id"]
    print("Контракты, изоляция, подписи и повторы проверены")


seed_second()
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (1440, 390):
        flow(browser, width)
    browser.close()
    contracts(pw.request.new_context())
