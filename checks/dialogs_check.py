"""Покупатель, вторая сессия и кабинет оператора на одноразовом стенде."""

import os
import subprocess
import sys
from pathlib import Path

from office_check import api, base, demo, login, owner, password, run, staff
from playwright.sync_api import expect, sync_playwright

if not __debug__ or os.getenv("SHOP_TEST_OFFICE") != "1":
    raise SystemExit("Требуется одноразовый стенд и SHOP_TEST_OFFICE=1.")

url = base + "/api/v1/consult"
headers = {"X-Shop-Request": "1"}
path = "/stores/" + demo + "/support"


def shot(p, name):
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    if len(sys.argv) > 1:
        p.screenshot(path=str(Path(sys.argv[1]) / f"{name}.png"), full_page=True)


def flow(browser, width, operator):
    small = width == 390
    p = browser.new_page(viewport={"width": width, "height": 920}, has_touch=small)
    errors = []
    p.on("pageerror", lambda e: print(e) or errors.append(str(e)))
    p.on("response", lambda r: print("Ошибка", r.status, r.url) if r.status >= 400 else None)
    p.goto(base + "/consultant/")
    p.set_default_timeout(12000)
    p.click("#profile")
    for name, value in [("name", "Анна"), ("price", "120000"), ("grams", "1600"), ("ram", "32")]:
        p.fill(f"[name={name}]", value)
    p.check("[name=use]")
    shot(p, f"{width}-profile")
    p.click("#preferences button")
    expect(p.locator("#profile")).to_have_text("Анна")
    if small:
        p.tap("#launcher")
    p.fill("#query", "Для разработки")
    p.press("#query", "Enter")
    p.wait_for_selector(".rating:enabled")
    assert p.locator("article").count() == 2
    p.click(".rating")
    p.fill("textarea", "Помогло сравнение")
    p.click('dialog button:text-is("Полезно")')
    expect(p.locator(".rating")).to_contain_text("Полезно")
    if small:
        p.keyboard.press("Escape")
    p.locator(".save").first.click()
    expect(p.locator(".save").first).to_contain_text("В избранном")
    if small:
        p.tap("#launcher")
    shot(p, f"{width}-dialogs")
    client = p.context.request

    def profile():
        return client.get(url + "/profile").json()

    cid = profile()["chats"][0]["id"]
    chat = url + "/chats/" + cid
    assert len(profile()["favorites"]) == 1
    assert other.get(chat).status == 404
    assert other.delete(chat).status == 404
    assert (
        client.post(chat + "/turn", headers=headers, data={"text": "Повтор", "revision": 0}).status
        == 409
    )
    api(operator.context.request, path + "/" + cid, expected=404)
    if os.getenv("SHOP_RESTART") and not small:
        subprocess.run(["docker", "compose", "restart", "api"], check=True)
        subprocess.run(["docker", "compose", "up", "-d", "--wait", "--no-deps", "api"], check=True)
    p.reload()
    if small:
        p.tap("#launcher")
    expect(p.locator(".rating")).to_contain_text("Полезно")
    p.click(".cite")
    expect(p.locator("dialog")).to_contain_text("Учебный адрес")
    p.keyboard.press("Escape")
    p.click("#favorites")
    expect(p.locator(".favoriteRow")).to_have_count(1)
    p.keyboard.press("Escape")
    p.click("#history")
    p.click(".choices .primary")
    expect(p.locator("dialog")).not_to_be_visible()
    p.fill("#query", "Ноутбук")
    p.press("#query", "Enter")
    p.wait_for_selector(".rating:enabled")
    assert p.locator("article").count() == 2
    assert len(profile()["chats"]) == 2
    p.click("#history")
    p.click('.historyRow:has-text("Для разработки")')
    expect(p.locator(".rating")).to_contain_text("Полезно")
    p.click("#handoff")
    p.click(".choices .primary")
    expect(p.locator("#handoff")).to_have_text("К помощнику")
    p.fill("#query", "Можно уточнить условия?")
    p.press("#query", "Enter")
    expect(p.locator("#send button")).to_be_enabled(timeout=12000)
    assert (
        client.post(chat + "/turn", headers=headers, data={"text": "Повтор", "revision": 3}).status
        == 409
    )
    operator.reload()
    operator.select_option("#stores", demo)
    operator.click('[data-index="support"]')
    operator.locator('#panel .row:has-text("Для разработки") button').last.click()
    expect(operator.locator("#panel")).to_contain_text("Можно уточнить условия?")
    operator.fill("[name=reply]", "Здравствуйте! Какой у вас вопрос?")
    operator.press("[name=reply]", "Enter")
    operator.wait_for_selector('button:text-is("Завершить обращение")')
    expect(p.locator(".operator")).to_contain_text("Здравствуйте", timeout=12000)
    shot(operator, f"{width}-operator")
    shot(p, f"{width}-handoff")
    operator.click('button:text-is("Завершить обращение")')
    expect(p.locator("#handoff")).to_have_text("Оператор", timeout=12000)
    api(operator.context.request, path + "/" + cid, expected=404)
    p.click('[data-a="clear"]')
    p.click("dialog .danger")
    expect(p.locator("dialog")).not_to_be_visible()
    assert client.get(chat).status == 404
    if small:
        p.keyboard.press("Escape")
    p.click("#profile")
    p.click("dialog .danger")
    p.click("dialog .danger")
    expect(p.locator("#profile")).to_have_text("Мой профиль")
    assert profile() == {}
    assert not errors, errors
    p.close()
    print("Сценарий пройден", width)


run("account", owner, "--owner", demo, "--create-stores", pwd=password)
run("account", staff, pwd=password)
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    operator = browser.new_page(viewport={"width": 1440, "height": 920})
    login(operator.context.request, owner)
    operator.goto(base)
    other = pw.request.new_context(extra_http_headers=headers)
    login(other, staff)
    api(
        operator.context.request,
        "/stores/" + demo + "/members",
        "PUT",
        {"email": staff, "permission": "analyst"},
    )
    api(other, path, expected=403)
    assert other.put(url + "/profile", data={"name": "Другой покупатель"}).ok
    for width in (1440, 390):
        operator.set_viewport_size({"width": width, "height": 920})
        flow(browser, width, operator)
    browser.close()
