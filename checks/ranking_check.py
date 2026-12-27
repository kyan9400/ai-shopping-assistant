"""Проверка поиска через внешний API на учебном наборе из шести позиций."""

import argparse
import json
import os
from pathlib import Path
from time import monotonic
from urllib.request import Request, urlopen

base = "http://127.0.0.1:" + os.getenv("SHOP_PORT", "8094") + "/api/v1/"
token = Path(".secrets/token").read_text().strip()


def ask(query, route="search", **params):
    req = Request(
        base + route,
        data=json.dumps({"query": query, **params}).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    start = monotonic()
    with urlopen(req, timeout=18) as res:
        data = json.load(res)
    elapsed = monotonic() - start
    assert data["channel"] == args.channel, (query, data["channel"])
    if args.channel == "fallback":
        print("Ответ без Ollama, с", round(elapsed, 3))
        assert elapsed < 8, elapsed
    items = data["items"]
    keys = [x["sku"] for x in items]
    assert len(set(keys)) == len(keys) <= 5 and "А05" not in keys
    assert all(
        x["version"] == data["version"]
        and x["available"]
        and x["reasons"]
        and x["url"].startswith("https://demo.example/")
        for x in items
    )
    return keys, data


if not __debug__:
    raise SystemExit("Включите проверки Python.")
parser = argparse.ArgumentParser()
parser.add_argument("channel", choices=["lexical", "hybrid", "fallback"])
args = parser.parse_args()
q = "Для разработки до 120 000 рублей, от 32 ГБ, до 1,6 кг"
keys, answer = ask(q, priority="memory", favorites=["А03"])
assert set(keys) == {"А01", "А02"}, keys
assert not ask(q, max_price_minor=11000000)[0]
assert ask("А02")[0][0] == "А02"
assert ask("ноутбук", "recommendations", priority="light")[0][0] == "А04"
assert "А01" not in ask("ноутбук", "recommendations", reference_sku="А01")[0]
assert not ask("ноутбук", favorites=["нет"])[1]["personalized"]
if args.channel == "hybrid":
    assert answer["multilingual"] and answer["personalized"]
    tasks = {
        "для программирования": "А01",
        "монтаж видео": "А02",
        "обучение нейросетей": "А03",
        "в командировку": "А04",
        "офисные документы": "А06",
        "software development": "А01",
        "video editing": "А02",
        "virtual machines": "А03",
        "business travel": "А04",
        "student homework": "А06",
    }
    ranks = []
    for query, target in tasks.items():
        result, _ = ask(query)
        rank = result.index(target) + 1 if target in result else 0
        print(query, "→", result[0], "ожидаемый артикул", target, "место", rank)
        ranks.append(rank)
    print(
        "Топ-1",
        ranks.count(1),
        "/",
        len(tasks),
        "MRR@5",
        round(sum(1 / r if r else 0 for r in ranks) / len(tasks), 3),
    )
    assert ranks.count(1) >= 8
    original, _ = ask("ноутбук")
    custom, result = ask("ноутбук", "recommendations", favorites=["А03"])
    assert result["personalized"] and custom.index("А03") < original.index("А03")
print("Ограничения, наличие, ранжирование и контекст проверены.")
