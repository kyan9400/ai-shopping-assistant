"""Обновление шести вымышленных предложений. Только учебный магазин."""

import argparse
import hashlib
import json
from uuid import UUID

from database.bootstrap import admin
from packages.core.embedding import document
from packages.core.runtime import MODEL, MULTI, STORE

SAMPLE = [
    ("А01", "Север", 32, 1450, 11490000, 1),
    ("А02", "Вектор", 32, 1600, 12000000, 1),
    ("А03", "Спектр", 64, 1500, 12000100, 1),
    ("А04", "Маяк", 16, 1280, 9990000, 1),
    ("А05", "Орбита", 32, 1350, 10990000, 0),
    ("А06", "Искра", 32, None, 10490000, 1),
]


def seed(model: str, store: UUID = STORE) -> None:
    uses = [
        "разработка программ и написание кода",
        "монтаж видео и обработка фотографий",
        "запуск виртуальных машин и обучение моделей",
        "лёгкий ноутбук для поездок и путешествий",
        "игры и развлечения",
        "учёба и работа с документами",
    ]
    sample = [
        (sku, title + " — " + uses[i] if model == MULTI else title, ram, g, price, stock)
        for i, (sku, title, ram, g, price, stock) in enumerate(SAMPLE)
    ]
    vectors = [document(title, ram, g, model) for _, title, ram, g, _, _ in sample]
    digest = hashlib.sha256(json.dumps([model, sample, vectors]).encode()).hexdigest()
    with admin() as db:
        if store == STORE:
            db.execute(
                "INSERT INTO shop.stores(store_id,host,region) VALUES(%s,'demo.example','Москва') ON CONFLICT DO NOTHING",
                (store,),
            )
        row = db.execute(
            "SELECT host FROM shop.stores WHERE store_id=%s FOR UPDATE", (store,)
        ).fetchone()
        if (
            not row
            or not str(row[0]).endswith(".example")
            or (store == STORE and row[0] != "demo.example")
        ):
            raise RuntimeError("Обновление разрешено только для учебного магазина .example")
        version = db.execute(
            """INSERT INTO shop.versions(store_id,digest,received,rejected,approved,encoder)
        VALUES(%s,%s,6,0,true,%s) ON CONFLICT(store_id,digest) DO UPDATE SET digest=excluded.digest RETURNING version_id""",
            (store, digest, model),
        ).fetchall()[0][0]
        for (sku, title, ram, weight, price, stock), v in zip(sample, vectors, strict=True):
            db.execute(
                "INSERT INTO shop.variants VALUES(%s,%s) ON CONFLICT DO NOTHING", (store, sku)
            )
            db.execute(
                """INSERT INTO shop.items(store_id,version_id,sku,title,category,ram_gb,weight_g,path,embedding)
              VALUES(%s,%s,%s,%s,'Ноутбуки',%s,%s,%s,%s::vector) ON CONFLICT DO NOTHING""",
                (store, version, sku, title, ram, weight, "/p/" + sku[-2:], json.dumps(v)),
            )
            db.execute(
                """INSERT INTO shop.offers VALUES(%s,%s,%s,%s,clock_timestamp()) ON CONFLICT(store_id,sku)
              DO UPDATE SET price_minor=excluded.price_minor,stock=excluded.stock,confirmed_at=excluded.confirmed_at""",
                (store, sku, price, stock),
            )
        db.execute("UPDATE shop.stores SET live_version=%s WHERE store_id=%s", (version, store))
    print("Обновлено шесть предложений. Кодировщик", model)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--ollama", action="store_true")
    group.add_argument(
        "--multilingual", action="store_true", help="Использовать Qwen3 для многоязычного поиска"
    )
    parser.add_argument("--store", type=UUID, default=STORE)
    args = parser.parse_args()
    seed(MULTI if args.multilingual else MODEL if args.ollama else "fixture", args.store)
