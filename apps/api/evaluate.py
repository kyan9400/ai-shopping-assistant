"""Воспроизводимый набор для каталога database.seed. Запуск внутри контейнера API."""

from apps.api.consultant import demo
from apps.api.ranking import Search, rank
from packages.core.runtime import STORE

GOLD = [
    ("Север", "А01"),
    ("Вектор", "А02"),
    ("Спектр", "А03"),
    ("Маяк", "А04"),
    ("Искра", "А06"),
    ("для программирования", "А01"),
    ("монтаж видео", "А02"),
    ("обучение нейросетей", "А03"),
    ("в командировку", "А04"),
    ("офисные документы", "А06"),
]


def run() -> None:
    with demo() as db:
        names = db.execute("""SELECT i.sku,i.title FROM shop.items i JOIN shop.stores s
          ON (i.store_id,i.version_id)=(s.store_id,s.live_version)""").fetchall()
    if not all(
        any(r["sku"] == sku and r["title"].startswith(name) for r in names)
        for name, sku in GOLD[:5]
    ):
        raise SystemExit("Требуется исходный учебный каталог.")
    ranks = []
    variants = set()
    for query, target in GOLD:
        result = rank(Search(query=query), demo)
        variants.add((result["version"], result["channel"]))
        choices = [item["sku"] for item in result["items"][:3]]
        ranks.append(choices.index(target) + 1 if target in choices else 0)
    if len(variants) != 1:
        raise SystemExit("Версия или режим поиска изменились. Повторите оценку.")
    version, channel = variants.pop()
    mrr = sum(1 / r for r in ranks if r) / len(ranks)
    with demo() as db:
        db.execute(
            """INSERT INTO shop.benchmarks(store_id,version,total,hits,mrr,channel)
         VALUES(%s,%s,%s,%s,%s,%s)""",
            (STORE, version, len(ranks), ranks.count(1), mrr, channel),
        )
    print("Топ-1", ranks.count(1), "из", len(ranks), "MRR@3", round(mrr, 3), channel)


if __name__ == "__main__":
    run()
