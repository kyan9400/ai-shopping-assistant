"""Проверки импорта на одноразовом стенде с установленной демонстрационной базой."""

import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from office_check import api, base, demo, login, owner, password, prefix, run, staff
from playwright.sync_api import expect, sync_playwright

if os.getenv("SHOP_TEST_OFFICE") != "1" or not __debug__:
    raise SystemExit("Требуется одноразовый стенд и SHOP_TEST_OFFICE=1.")


def csv(bad, size=100):
    rows = ["sku;title;category;price;stock;url;updated_at;ram_gb;weight_g"]
    for i in range(1, size + 1):
        price = "нет" if i <= bad else "1000,25"
        rows.append(f"T{i:03};Модель {i};Ноутбуки;{price};10;/p/{i};2024-01-01T10:00:00Z;32;1400")
    return "\n".join(rows).encode()


def upload(client, path, data, fmt="csv", status=202):
    res = client.post(
        base + "/api/v1/office" + path + "/imports?fmt=" + fmt,
        headers={"X-Shop-Request": "1", "Content-Type": "application/octet-stream"},
        data=data,
    )
    assert res.status == status, (res.status, res.text()[:280])
    return res.json()


def wait(client, path, job):
    for _ in range(75):
        result = api(client, path + "/imports/" + job["job_id"])
        if result["state"] not in ("queued", "running"):
            print(result["format"], result["state"], result["message"])
            return result
        time.sleep(0.6)
    raise RuntimeError("Обработка не завершилась")


def browser_test(browser, width, sid):
    p = browser.new_page(viewport={"width": width, "height": 920}, has_touch=width < 500)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.goto(base)
    p.fill("[name=email]", owner)
    p.fill("[name=password]", password)
    p.press("[name=password]", "Enter")
    p.select_option("#stores", sid)
    expect(p.locator("h1")).to_have_text("Учебный")
    p.click("#next")
    expect(p.locator("#results")).to_contain_text("T100")
    p.fill("#find", "T001")
    expect(p.locator("#results .row")).to_have_count(1)
    p.click("[data-index=imports]")
    p.set_input_files("[name=file]", "docs/catalog/sample.xlsx")
    p.click("#upload button")
    expect(p.locator("#report")).to_contain_text("Север Про", timeout=30000)
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    if len(sys.argv) > 1:
        p.screenshot(path=str(Path(sys.argv[1]) / f"{width}-import.png"), full_page=True)
    if width == 1440:
        p.click("#report [data-job=release]")
        p.click("#release .primary")
        expect(p.locator("#notice")).to_contain_text("Опубликована")
    assert not errors, errors
    p.close()


run("account", owner, "--owner", demo, "--create-stores", pwd=password)
run("account", staff, pwd=password)
with sync_playwright() as pw:
    a = pw.request.new_context()
    b = pw.request.new_context()
    login(a, owner)
    login(b, staff)
    sid = api(
        a,
        "/stores",
        "POST",
        {"name": "Учебный", "host": prefix + ".example", "region": "Москва"},
        201,
    )["store_id"]
    path = "/stores/" + sid
    upload(b, path, csv(0), status=404)
    api(a, path + "/members", "PUT", {"email": staff, "permission": "analyst"})
    upload(b, path, csv(0), status=403)
    api(a, path + "/members", "PUT", {"email": staff, "permission": "catalog"})
    upload(b, path, b"", status=422)
    upload(b, path, b"a" * (4194304 + 1), status=413)
    failed = wait(b, path, upload(b, path, b"abc", "xlsx"))
    assert failed["state"] == "failed"
    bad = wait(b, path, upload(b, path, csv(3)))
    assert bad["state"] == "blocked" and [e["line"] for e in bad["errors"]] == [2, 3, 4]

    def publish(v, old, status=200):
        return api(b, path + f"/versions/{v}/publish", "POST", {"previous": old}, status)

    publish(bad["version_id"], None, 409)
    good = wait(b, path, upload(b, path, csv(0)))
    assert good["state"] == "ready" and len(good["preview"]) == 10 and not api(b, path)["items"]
    for _ in range(2):
        repeat = upload(b, path, csv(0))
        assert repeat["duplicate"] and repeat["job_id"] == good["job_id"]
    v = good["version_id"]
    assert publish(v, None)["updated"] == 100
    assert len(api(b, path)["items"]) == 100
    boundary = wait(b, path, upload(b, path, csv(2)))
    assert boundary["state"] == "ready" and boundary["rejected"] == 2
    publish(boundary["version_id"], None, 409)
    change = {
        "sku": "T001",
        "price_minor": 567800,
        "stock": 0,
        "confirmed_at": "2025-01-01T00:00:00Z",
    }

    def sync(changes, status=200):
        return api(b, path + "/offers/sync", "POST", {"changes": changes}, status)

    assert sync([change])["updated"] == 1
    assert sync([change | {"stock": 10, "confirmed_at": "2024-02-01T00:00:00Z"}])["ignored"] == [
        "T001"
    ]
    sync(
        [
            change | {"confirmed_at": "2025-02-01T00:00:00Z", "stock": 7},
            change | {"sku": "missing"},
        ],
        422,
    )
    sync([change | {"confirmed_at": (datetime.now(UTC) + timedelta(days=2)).isoformat()}], 422)
    assert api(b, path)["items"][0]["stock"] == 0
    y = wait(b, path, upload(b, path, Path("docs/catalog/sample.yml").read_bytes(), "yml"))
    publish(y["version_id"], v)
    assert len(api(b, path)["items"]) == 2
    publish(v, y["version_id"])
    assert api(b, path)["items"][0]["stock"] == 0
    api(a, "/stores/" + demo + "/imports/" + good["job_id"], expected=404)
    print("Порог, повтор, смена версий, изоляция и синхронизация проверены.")
    browser = pw.chromium.launch()
    for width in [390, 1440]:
        browser_test(browser, width, sid)
    browser.close()
    print("Кабинет проверен.")
    large = wait(b, path, upload(b, path, csv(0, 5000)))
    assert large["state"] == "ready" and large["received"] == 5000
    publish(large["version_id"], api(b, path + "/imports")["active"])
    assert len(api(b, path)["items"]) == 5000
    print("Все 5 000 товаров доступны через кабинет.")
