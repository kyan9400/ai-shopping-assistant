"""Проверка сквозного запроса Grafana → Prometheus → FastAPI."""

import base64
import json
import os
import time
from pathlib import Path
from urllib.request import Request, urlopen

if not __debug__:
    raise SystemExit("Запустите без -O.")
base = "http://127.0.0.1:" + os.getenv("GRAFANA_PORT", "3100")
token = base64.b64encode(b"admin:" + Path(".secrets/grafana").read_bytes().strip()).decode()


def get(path):
    req = Request(base + "/api/" + path, headers={"Authorization": "Basic " + token})
    with urlopen(req, timeout=10) as response:
        return json.load(response)


prefix = "datasources/proxy/uid/shop-prom/api/v1/"
for _ in range(15):
    result = get(prefix + "query?query=up")["data"]["result"]
    if any(v["metric"]["job"] == "shop" and v["value"][1] == "1" for v in result):
        break
    time.sleep(2)
else:
    raise SystemExit("Нет успешного опроса API")
assert len(get("dashboards/uid/shop-health")["dashboard"]["panels"]) == 8
assert len(get(prefix + "rules")["data"]["groups"][0]["rules"]) == 4
print("Grafana читает метрики API. Загружены 8 панелей и 4 правила.")
