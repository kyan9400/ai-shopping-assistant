"""Влияние избранного на выдачу новых диалогов в учебном каталоге Qwen3."""

import json
import os
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor, Request, build_opener

if not __debug__ or os.getenv("SHOP_TEST_OFFICE") != "1":
    raise SystemExit("Требуется одноразовый стенд и SHOP_TEST_OFFICE=1.")

base = "http://127.0.0.1:" + os.getenv("SHOP_PORT", "8094") + "/api/v1/consult"
client = build_opener(HTTPCookieProcessor(CookieJar()))


def call(path, method, **body):
    req = Request(
        base + path,
        method=method,
        headers={"X-Shop-Request": "1", "Content-Type": "application/json"},
        data=json.dumps(body).encode() if body else None,
    )
    with client.open(req, timeout=18) as res:
        if path.endswith("/turn"):
            events = res.read().decode().strip().split("\n\n")
            assert events[-1].startswith("event: done")
            return next(
                json.loads(e.split("data: ")[1]) for e in events if e.startswith("event: products")
            )
        return json.load(res)


def search(personal, query="ноутбук"):
    cid = call("/chats", "POST")["id"]
    products = call("/chats/" + cid + "/turn", "POST", text=query, revision=0)
    assert products["channel"] == "hybrid" and products["personalized"] == personal, products
    return [x["sku"] for x in products["items"]]


call("/profile", "PUT", name="Тест")
try:
    call("/profile/favorite", "PUT", sku="А03", selected=True)
    original = search(False)
    call("/profile", "PUT", name="Тест", use_favorites=True)
    ranked = search(True)
    print("Без учёта избранного", original, "С учётом", ranked)
    assert "А03" in ranked and (
        "А03" not in original or ranked.index("А03") < original.index("А03")
    )
    assert "А03" not in search(True, "Ноутбук до 120 000 рублей")
    call("/profile/favorite", "PUT", sku="А03", selected=False)
    assert search(False) == original
    print("Проверены приоритет бюджета и отключение персонализации")
finally:
    call("/profile", "DELETE")
