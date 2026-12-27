"""Кабинет на одноразовом стенде с активной учебной версией Qwen3."""

import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from office_check import api, base, demo, login, owner, password, prefix, run, staff
from playwright.sync_api import expect, sync_playwright

if os.getenv("SHOP_TEST_OFFICE") != "1" or not __debug__:
    raise SystemExit("Требуется одноразовый стенд и SHOP_TEST_OFFICE=1.")


def check(browser, width):
    p = browser.new_page(viewport={"width": width, "height": 920}, has_touch=width < 500)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.goto(base)
    p.fill("[name=email]", owner)
    p.fill("[name=password]", password)
    p.press("[name=password]", "Enter")
    p.select_option("#stores", demo)
    p.click("[data-index=discovery]")
    p.fill("[name=query]", "Для разработки до 120 000 ₽, 32 ГБ, до 1,6 кг")
    p.click("#discover .primary")
    expect(p.locator(".suggestion")).to_have_count(2, timeout=15000)
    expect(p.locator("#summary")).to_contain_text("Многоязычный")
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    if len(sys.argv) > 1:
        p.screenshot(path=str(Path(sys.argv[1]) / f"{width}-search.png"), full_page=True)
    p.click('[data-like="А01"]')
    expect(p.locator('[data-like="А01"]')).to_have_attribute("aria-pressed", "true", timeout=15000)
    p.click('[data-similar="А01"]')
    expect(p.locator(".suggestion")).to_have_count(1, timeout=15000)
    expect(p.locator(".suggestion")).to_contain_text("А02")
    p.click("#discover [type=reset]")
    expect(p.locator("#signals")).to_be_empty()
    expect(p.locator(".suggestion")).to_have_count(0)
    assert not errors, errors
    p.close()
    print("Подбор в кабинете проверен", width)


run("account", owner, "--owner", demo, "--create-stores", pwd=password)
run("account", staff, pwd=password)
with sync_playwright() as pw:
    a = pw.request.new_context()
    b = pw.request.new_context()
    login(a, owner)
    login(b, staff)
    path = "/stores/" + demo
    body = {"query": "А01", "favorites": ["А01"]}
    api(b, path + "/search", "POST", body, 404)
    api(a, path + "/members", "PUT", {"email": staff, "permission": "analyst"})
    api(b, path + "/search", "POST", body, 403)
    sid = api(
        a,
        "/stores",
        "POST",
        {"name": "Новый", "host": prefix + ".example", "region": "Москва"},
        201,
    )["store_id"]
    other = "/stores/" + sid
    api(a, other + "/search", "POST", body, 409)
    feed = (
        Path("docs/catalog/sample.csv")
        .read_text("utf-8-sig")
        .replace("2024-01-01T00:00:00+00:00", datetime.now(UTC).replace(microsecond=0).isoformat())
    )
    upload = a.post(
        base + "/api/v1/office" + other + "/imports?fmt=csv&multilingual=true",
        headers={"X-Shop-Request": "1", "Content-Type": "application/octet-stream"},
        data=feed.encode(),
    )
    assert upload.status == 202, upload.text()
    for _ in range(90):
        job = api(a, other + "/imports/" + upload.json()["job_id"])
        if job["state"] not in ("queued", "running"):
            break
        time.sleep(1)
    assert job["state"] == "ready" and job["encoder"] == "qwen3-embedding:0.6b", job["message"]
    api(a, other + f"/versions/{job['version_id']}/publish", "POST", {"previous": None})
    items = api(a, other + "/search", "POST", body)
    assert items["multilingual"] and not items["personalized"]
    assert {x["sku"] for x in items["items"]} == {"S01", "S02"}
    print("Импорт с Qwen3 и изоляция профиля проверены.")
    browser = pw.chromium.launch()
    for width in [1440, 390]:
        check(browser, width)
    browser.close()
