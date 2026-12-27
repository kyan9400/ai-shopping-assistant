"""Сквозной прогон с новым событием. Запускать из корня проекта."""

import json
import os
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

if not __debug__:
    raise RuntimeError("Проверки Python отключены")
base = "http://127.0.0.1:" + os.getenv("SHOP_PORT", "8094")


def post(route, body, key="token", expected=200):
    token = (Path(".secrets") / key).read_text().strip()
    req = Request(
        base + "/api/v1/" + route,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    try:
        with urlopen(req, timeout=18) as response:
            status, data = response.status, json.load(response)
    except HTTPError as exc:
        status, data = exc.code, json.load(exc)
    assert status == expected, (status, data)
    return data


def compose(*args, body=None):
    return subprocess.check_output(
        ["docker", "compose", "exec", "-T", *args], input=body, encoding="utf8", timeout=100
    ).strip()


for _ in range(50):
    try:
        with urlopen(base + "/ready", timeout=5) as ready:
            if ready.status == 200:
                break
    except (TimeoutError, URLError, ConnectionError):
        pass
    time.sleep(2)
else:
    raise RuntimeError("Сервер не готов")
query = {"query": "Ноутбук", "max_price_minor": 12000000, "min_ram_gb": 32, "max_weight_g": 1600}
items = post("search", query)["items"]
assert {x["sku"] for x in items} == {"А01", "А02"}, items
assert post("search", query | {"max_price_minor": 11000000})["mode"] == "empty"
print("Подборка и пустой ответ проверены", flush=True)
event = json.loads(Path("contracts/event.json").read_text("utf8"))
eid = str(uuid4())
event.update(event_id=eid, session_id=str(uuid4()))
assert not post("events", event, "connector")["duplicate"]
assert post("events", event, "connector")["duplicate"]
post("events", event | {"kind": "shown"}, "connector", 409)
post("events", event, "token", 401)
probe = """
import sys,json,time
from confluent_kafka import Consumer
from packages.core.runtime import TOPIC
expected=json.loads(sys.argv[1])
c=Consumer({"bootstrap.servers":"kafka:9092","group.id":"probe-"+expected["event_id"],"enable.auto.commit":False,"auto.offset.reset":"earliest"})
try:
 c.subscribe([TOPIC])
 end=time.monotonic()+70
 while time.monotonic()<end:
    msg=c.poll(1)
    if not msg or msg.error():
        continue
    val=json.loads(msg.value())
    if val["event_id"]==expected["event_id"]:
        assert msg.key().decode()==val["store_id"]+":"+val["session_id"]
        from datetime import datetime
        assert datetime.fromisoformat(val.pop("occurred_at"))==datetime.fromisoformat(expected.pop("occurred_at"))
        assert val==expected
        break
 else:
    raise RuntimeError("Не получено событие Kafka")
finally:
 c.close()
"""
compose("worker", "python", "-", json.dumps(event), body=probe)
for _ in range(20):
    receipt = compose(
        "db",
        "psql",
        "-U",
        "postgres",
        "-d",
        "shopping",
        "-Atc",
        f"SELECT count(*),count(sent_at) FROM shop.outbox WHERE event_id='{eid}'",
    )
    if receipt == "1|1":
        break
    time.sleep(0.5)
else:
    raise AssertionError(f"Ожидалась одна подтверждённая запись, получено {receipt}")
print("Проверены запись, повтор, конфликт и подтверждённое сообщение Kafka.")
