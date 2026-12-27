"""Проверка кабинета. Создаёт временные данные только на одноразовом стенде."""

import os
import secrets
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

base = "http://127.0.0.1:" + os.getenv("SHOP_PORT", "8094")
demo = "00000000-0000-4000-8000-000000000001"
prefix = uuid4().hex[:8]
owner = f"owner-{prefix}@shop.test"
staff = f"staff-{prefix}@shop.test"
password = secrets.token_urlsafe(24)


def run(module, *args, pwd=""):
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
            "database." + module,
            *args,
        ],
        input=pwd,
        encoding="utf-8",
        check=True,
        timeout=140,
    )


def api(client, path, method="GET", body=None, expected=200):
    response = client.fetch(
        base + "/api/v1/office" + path, method=method, headers={"X-Shop-Request": "1"}, data=body
    )
    assert response.status == expected, (path, response.status, response.text()[:200])
    return response.json()


def login(client, email):
    api(client, "/login", "POST", {"email": email, "password": password})
    cookie = client.storage_state()["cookies"][0]
    assert cookie["httpOnly"] and cookie["sameSite"] == "Strict"
    return api(client, "/me")


def check_scope(actor, store, expected):
    probe = """import sys
from packages.core.runtime import connect
with connect('office') as db:
    db.execute("SELECT set_config('app.actor',%s,true),set_config('app.store',%s,true)",(sys.argv[1],sys.argv[2]))
    total=db.execute("SELECT count(*) AS amount FROM shop.offers").fetchone()["amount"]
    assert total==int(sys.argv[3]),total
    if not total:
        assert db.execute("UPDATE shop.offers SET stock=stock").rowcount==0
    db.rollback()
    assert not db.execute("SELECT 1 FROM shop.offers").fetchone()
"""
    subprocess.run(
        ["docker", "compose", "exec", "-T", "api", "python", "-", actor, store, str(expected)],
        input=probe,
        encoding="utf-8",
        check=True,
        timeout=60,
    )


def exercise(pw):
    a = pw.request.new_context()
    b = pw.request.new_context()
    api(a, "/me", expected=401)
    assert a.post(base + "/api/v1/office/login", data={}).status == 403
    assert (
        a.post(
            base + "/api/v1/office/login",
            headers={"Origin": "https://other.invalid", "X-Shop-Request": "1"},
            data={},
        ).status
        == 403
    )
    api(a, "/login", "POST", {"email": owner, "password": "ошибка"}, 401)
    first = login(a, owner)
    second = login(b, staff)
    assert not second["stores"]
    one = "/stores/" + demo
    config = {"name": "Второй магазин", "host": prefix + ".example", "region": "Казань"}
    api(b, "/stores", "POST", config, 403)
    sid = api(a, "/stores", "POST", config, 201)["store_id"]
    two = "/stores/" + sid
    api(a, "/stores", "POST", config, 409)
    api(a, two, "PATCH", {"name": "Восток", "region": "Казань"})
    assert len(api(a, "/me")["stores"]) == 2
    run("seed", "--store", sid)
    api(a, one + "/members", "PUT", {"email": owner, "permission": "analyst"}, 409)
    api(a, one + "/members/" + first["actor_id"], "DELETE", expected=409)
    api(a, one + "/members", "PUT", {"email": staff, "permission": "analyst"})
    check_scope(second["actor_id"], demo, 0)
    result = api(b, one)
    assert set(result) == {"stats", "permission"}
    assert [s["store_id"] for s in api(b, "/me")["stores"]] == [demo]
    api(b, two, expected=404)
    api(b, two, "PATCH", {"name": "Тест", "region": "Рязань"}, 404)
    api(b, one + "/members", "PUT", {"email": staff, "permission": "owner"}, 403)
    before = api(a, one)["items"][0]
    payload = {"confirmed_at": before["confirmed_at"], "price_minor": 12300000, "stock": 7}
    path = "/offers/" + before["sku"]
    api(b, one + path, "PUT", payload, 403)
    api(a, one + "/members", "PUT", {"email": staff, "permission": "catalog"})
    assert set(api(b, one)) == {"items", "permission"}
    check_scope(second["actor_id"], demo, 6)
    check_scope(second["actor_id"], sid, 0)
    api(b, two + path, "PUT", payload, 404)
    assert api(a, two)["items"][0]["sku"] == before["sku"]
    payload["confirmed_at"] = api(a, two)["items"][0]["confirmed_at"]
    api(a, two + path, "PUT", payload)
    api(a, two + path, "PUT", payload, 409)
    assert api(a, two)["items"][0]["price_minor"] == 12300000
    assert api(b, one)["items"][0] == before
    assert not api(a, two)["stats"]
    assert api(a, two)["audit"][0]["target"] == before["sku"]
    api(a, one + "/members/" + second["actor_id"], "DELETE")
    api(b, one, expected=404)
    assert not api(b, "/me")["stores"]
    run("account", staff, "--reset", pwd=secrets.token_urlsafe(24))
    api(b, "/me", expected=401)
    api(a, "/logout", "POST")
    api(a, "/me", expected=401)
    print("Сеансы, три роли, два магазина, журнал и конфликт версий проверены.", flush=True)
    browser = pw.chromium.launch()
    for width in [1440, 390]:
        screen(browser, width, sid)
    browser.close()
    bad = {"email": prefix + "@missing.test", "password": "ошибка"}
    for _ in range(10):
        api(b, "/login", "POST", bad, 401)
    api(b, "/login", "POST", bad, 429)


def screen(browser, width, sid):
    p = browser.new_page(viewport={"width": width, "height": 920}, has_touch=width < 500)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))

    def capture(name):
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if len(sys.argv) > 1:
            p.screenshot(path=str(Path(sys.argv[1]) / f"{width}-{name}.png"), full_page=True)

    p.goto(base)
    expect(p.locator("#login")).to_be_visible()
    capture("login")
    p.fill("[name=email]", owner)
    p.fill("[name=password]", password)
    p.press("[name=password]", "Enter")
    p.select_option("#stores", demo, timeout=8000)
    expect(p.locator("#panel")).to_contain_text("Север")
    capture("catalog")
    p.locator("[data-action=offer]").first.click()
    p.keyboard.press("Escape")
    p.select_option("#stores", sid)
    expect(p.locator("h1")).to_have_text("Восток")
    p.locator("[data-index=members]").click()
    expect(p.locator("#panel")).to_contain_text(owner)
    capture("members")
    p.locator("[data-action=edit]").click()
    p.fill("[name=region]", "Казань")
    p.click("dialog .primary")
    expect(p.locator("#notice")).to_contain_text("сохранены")
    p.click("#logout")
    expect(p.locator("#login")).to_be_visible()
    assert not errors, errors
    p.close()
    print(width, "кабинет проверен")


if __name__ == "__main__":
    if not __debug__ or os.getenv("SHOP_TEST_OFFICE") != "1":
        raise SystemExit("Требуется одноразовый стенд и SHOP_TEST_OFFICE=1.")
    run("account", owner, "--owner", demo, "--create-stores", pwd=password)
    run("account", staff, pwd=password)
    with sync_playwright() as pw:
        exercise(pw)
