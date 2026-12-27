"""Автономная проверка пользовательских сценариев. Требуется Playwright."""

import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def check():
    url = (Path(__file__).resolve().parents[1] / "apps/web/index.html").as_uri()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w in [1440, 390, 1024, 768, 320]:
            verify(browser, w, url, Path(sys.argv[1]) if len(sys.argv) > 1 else None)
        browser.close()


def verify(browser, w, url, directory=None, offline=False):
    p = browser.new_page(
        viewport={"width": w, "height": 900}, has_touch=w <= 900, reduced_motion="reduce"
    )
    if offline:
        p.context.set_offline(True)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    p.goto(url)
    p.keyboard.press("Tab")
    expect(p.locator("nav button").first).to_be_focused()

    def capture(name):
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth"), (w, name)
        if directory is not None and w in [1440, 390]:
            p.screenshot(path=str(directory / f"{w}-{name}.png"), full_page=w > 900)

    def click(a):
        p.locator(f'[data-a="{a}"]').first.click()

    def chat():
        if w <= 900:
            p.locator("#launcher").tap()

    expect(p.locator("article")).to_have_count(2)
    capture("shop")
    if w <= 900:
        assert p.evaluate(
            "document.querySelector('#view').getBoundingClientRect().bottom <= document.querySelector('#launcher').getBoundingClientRect().top"
        )
        p.locator(".price").last.scroll_into_view_if_needed()
        p.locator("#view").evaluate("el=>el.scrollTop=0")
    click("detail")
    expect(p.locator("dialog")).to_contain_text("Север")
    p.keyboard.press("Escape")
    click("compare")
    expect(p.locator(".note")).to_contain_text("150 г")
    expect(p.locator(".note")).to_contain_text("5 100")
    capture("compare")
    click("shop")
    chat()
    capture("chat")
    p.locator("#query").fill("Что выбрать?")
    p.keyboard.press("Enter")
    expect(p.locator("#messages")).to_contain_text("Укажите бюджет")
    p.locator("#query").fill("До 110 000 ₽")
    p.keyboard.press("Enter")
    expect(p.locator("#view")).to_contain_text("Нет подходящих")
    expect(p.locator(".tags")).to_contain_text("32 ГБ")
    expect(p.locator(".tags")).to_contain_text("1,6 кг")
    capture("empty")
    click("filters")
    p.locator("[name=p]").fill("120001")
    p.locator("#filters button").click()
    expect(p.locator("article")).to_have_count(3)
    click("toggle")
    p.locator(".select").last.click()
    click("compare")
    expect(p.locator(".pair").first).to_contain_text("Спектр")
    click("admin")
    expect(p.locator(".numbers h2").last).to_have_text("1")
    capture("admin")
    click("shop")
    chat()
    click("clear")
    click("confirm")
    expect(p.locator("article")).to_have_count(5)
    assert not errors, errors
    print(w, "готово")
    p.close()


if __name__ == "__main__":
    check()
