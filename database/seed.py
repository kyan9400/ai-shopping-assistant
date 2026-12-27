"""Обновление шести вымышленных предложений. Только учебный магазин."""

import hashlib
import json
import sys

from database.bootstrap import admin
from packages.core.runtime import MODEL, STORE, vector

SAMPLE = [
    ("А01", "Север", 32, 1450, 11490000, 1),
    ("А02", "Вектор", 32, 1600, 12000000, 1),
    ("А03", "Спектр", 64, 1500, 12000100, 1),
    ("А04", "Маяк", 16, 1280, 9990000, 1),
    ("А05", "Орбита", 32, 1350, 10990000, 0),
    ("А06", "Искра", 32, None, 10490000, 1),
]


def seed(model: str) -> None:
    vectors = [vector("Ноутбук " + str(row[1]), model) for row in SAMPLE]
    digest = hashlib.sha256(json.dumps([model, SAMPLE, vectors]).encode()).hexdigest()
    with admin() as db:
        db.execute(
            "INSERT INTO shop.stores(store_id,host,region) VALUES(%s,'demo.example','Москва') ON CONFLICT DO NOTHING",
            (STORE,),
        )
        if not db.execute(
            "SELECT 1 FROM shop.stores WHERE store_id=%s AND host='demo.example' FOR UPDATE",
            (STORE,),
        ).fetchone():
            raise RuntimeError("Обновление разрешено только для учебного магазина")
        version = db.execute(
            """INSERT INTO shop.versions(store_id,digest,received,rejected,approved,encoder)
        VALUES(%s,%s,6,0,true,%s) ON CONFLICT(store_id,digest) DO UPDATE SET digest=excluded.digest RETURNING version_id""",
            (STORE, digest, model),
        ).fetchall()[0][0]
        for (sku, title, ram, weight, price, stock), v in zip(SAMPLE, vectors, strict=True):
            db.execute(
                "INSERT INTO shop.variants VALUES(%s,%s) ON CONFLICT DO NOTHING", (STORE, sku)
            )
            db.execute(
                """INSERT INTO shop.items(store_id,version_id,sku,title,category,ram_gb,weight_g,path,embedding)
              VALUES(%s,%s,%s,%s,'Ноутбуки',%s,%s,%s,%s::vector) ON CONFLICT DO NOTHING""",
                (STORE, version, sku, title, ram, weight, "/p/" + sku[-2:], json.dumps(v)),
            )
            db.execute(
                """INSERT INTO shop.offers VALUES(%s,%s,%s,%s,clock_timestamp()) ON CONFLICT(store_id,sku)
              DO UPDATE SET price_minor=excluded.price_minor,stock=excluded.stock,confirmed_at=excluded.confirmed_at""",
                (STORE, sku, price, stock),
            )
        db.execute("UPDATE shop.stores SET live_version=%s WHERE store_id=%s", (version, STORE))
    print("Обновлено шесть предложений. Кодировщик", model)


if __name__ == "__main__":
    seed(MODEL if sys.argv[1:] == ["--ollama"] else "fixture")
