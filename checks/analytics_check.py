"""Отдельный стенд с исходным каталогом. Синтетические события не являются продажами."""

import hashlib
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from office_check import api, base, demo, login, owner, password, run, staff
from playwright.sync_api import expect, sync_playwright

if os.getenv("SHOP_TEST_OFFICE") != "1" or not __debug__:
    raise SystemExit("Требуется одноразовый стенд и SHOP_TEST_OFFICE=1.")

store = "/stores/" + demo
path = store + "/analytics"
headers = {"X-Shop-Request": "1"}
connector = {"Authorization": "Bearer " + Path(".secrets/connector").read_text().strip()}


def send(c, sid, stage, dt, group="A", event_id=None):
    data = dict(
        store_id=demo,
        session_id=sid,
        event_id=event_id or str(uuid4()),
        kind=stage,
        cohort=group,
        occurred_at=dt.isoformat(),
    )
    res = c.post(base + "/api/v1/events", data=data, headers=connector)
    assert res.ok, res.text()
    return res.json()["duplicate"]


def fixture(c):
    before = api(c, path)
    t = datetime.now(timezone.utc) - timedelta(hours=1)
    for i, steps in enumerate(
        [
            ["search", "shown", "click", "cart"],
            ["search", "cart"],
            ["search", "click"],
            ["search", "shown", "cart"],
            ["search", "shown"],
        ]
    ):
        sid = str(uuid4())
        for j, k in reversed(list(enumerate(steps))):
            eid = str(uuid4())
            when = t + timedelta(minutes=31 if i == 3 and k == "cart" else j)
            assert not send(c, sid, k, when, event_id=eid)
            assert send(c, sid, k, when, event_id=eid)
        if i == 4:
            send(c, sid, "click", t + timedelta(minutes=2), "B")
    after = api(c, path)
    for key, n in dict(
        searches=4, shown=2, clicks=1, carts=2, through=1, mature=4, converted=2
    ).items():
        assert after["funnel"][key] - before["funnel"][key] == n, (key, after)
    assert after["conflicts"] == before["conflicts"] + 1
    assert after["arms"] == before["arms"]
    assert after["incomplete"] and after["missing"] == before["missing"] + 1
    assert after["comparison"] is None


def shot(p, name):
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    if len(sys.argv) > 1:
        p.screenshot(path=str(Path(sys.argv[1]) / f"{name}.png"), full_page=True)


def trial(browser, group, width):
    p = browser.new_page(viewport={"width": width, "height": 920}, has_touch=width < 500)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    prefix = str(uuid4())
    value = next(
        prefix + str(i)
        for i in range(1000)
        if "ABC"[int(hashlib.sha256(("laptop-v1:" + prefix + str(i)).encode()).hexdigest(), 16) % 3]
        == group
    )
    p.context.add_cookies(
        [{"name": "shop_bucket", "value": value, "url": base + "/api/v1/consult/"}]
    )
    p.set_default_timeout(18000)
    p.goto(base + "/consultant/?trial=1")
    with p.expect_response(
        lambda r: r.url.endswith("/api/v1/consult") and r.request.method == "POST"
    ) as req:
        p.click('[data-a="sample"]:enabled')
    res = req.value
    assert res.headers["x-shop-cohort"] == group
    p.wait_for_selector("#messages[data-mode]", state="attached")
    assert p.locator("article").count() == 2
    assert (p.locator("#messages").get_attribute("data-mode") == "search") == (group != "C")
    if group == "C" and width < 500:
        p.keyboard.press("Escape")
    shot(p, f"{width}-trial-{group}")
    p.locator("article button.outline").first.click()
    expect(p.locator("dialog")).to_contain_text("Учебный адрес", timeout=12000)
    assert (
        p.context.request.post(base + "/api/v1/consult/trial", headers=headers, data={}).json()[
            "cohort"
        ]
        == group
    )
    assert not errors, errors
    p.close()


run("account", owner, "--owner", demo, "--create-stores", pwd=password)
run("account", staff, pwd=password)
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    a = pw.request.new_context()
    b = pw.request.new_context()
    login(a, owner)
    login(b, staff)
    api(b, path, expected=404)
    api(a, store + "/members", "PUT", dict(email=staff, permission="catalog"))
    api(b, path, expected=403)
    api(a, store + "/members", "PUT", dict(email=staff, permission="analyst"))
    api(b, path)
    assert a.post(base + "/api/v1/consult/trial", headers=headers, data={}).status == 403
    fixture(a)
    old = api(a, path)
    for group in "ABC":
        trial(browser, group, 1440)
    trial(browser, "A", 390)
    data = api(a, path)
    assert data["quality"]["turns"] == old["quality"]["turns"] + 1
    assert (
        data["quality"]["claims"] > 0 and data["quality"]["supported"] == data["quality"]["claims"]
    )
    for group, n in zip("ABC", [2, 1, 1], strict=True):
        assert data["arms"][group]["clicks"] - old["arms"][group]["clicks"] == n
    assert a.get(base + "/metrics").status == 401
    metrics = a.get(
        base + "/metrics",
        headers={"Authorization": "Bearer " + Path(".secrets/metrics").read_text().strip()},
    )
    assert metrics.ok and "shop_claims_total" in metrics.text() and "А01" not in metrics.text()
    for width in [1440, 390]:
        p = browser.new_page(viewport={"width": width, "height": 940}, has_touch=width == 390)
        errors = []
        p.on("pageerror", lambda e, log=errors: log.append(str(e)))
        login(p.context.request, owner)
        p.goto(base)
        p.select_option("#stores", demo)
        p.click('[data-index="stats"]')
        p.wait_for_selector(".analysisPair")
        shot(p, f"{width}-analytics")
        p.select_option("#period", "30")
        expect(p.locator(".arm")).to_have_count(3)
        assert not errors, errors
        p.close()
    browser.close()
    print("События, изоляция, воронка, три варианта, метрики и кабинет проверены")
