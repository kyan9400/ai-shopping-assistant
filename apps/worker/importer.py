"""Обработчик очереди импорта. Транзакция подготовки не меняет активный каталог."""

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from packages.core.catalog import InvalidFile, Report, parse
from packages.core.embedding import document
from packages.core.runtime import connect, vector

Job = dict[str, Any]
HEARTBEAT = Path("/tmp/importer")


def claim() -> Job | None:
    with connect("loader") as db:
        db.execute("""UPDATE shop.imports SET state='failed',message='Превышено число попыток обработки.'
        WHERE state='running' AND attempts>=3 AND available_at<=now()""")
        return db.execute("""WITH candidate AS (
        SELECT job_id FROM shop.imports WHERE state IN ('queued','running') AND available_at<=now()
        ORDER BY available_at FOR UPDATE SKIP LOCKED LIMIT 1)
        UPDATE shop.imports j SET state='running',attempts=attempts+1,available_at=now()+interval '2 minutes'
        FROM candidate c WHERE j.job_id=c.job_id RETURNING j.*""").fetchone()


def mark(job: Job, reason: str, retry: bool) -> None:
    again = retry and job["attempts"] < 3
    with connect("loader") as db:
        db.execute(
            """UPDATE shop.imports SET state=%s,message=%s,
        available_at=now()+interval '5 seconds',payload=CASE WHEN %s THEN payload ELSE NULL END
        WHERE job_id=%s AND attempts=%s AND state='running'""",
            ("queued" if again else "failed", reason, retry, job["job_id"], job["attempts"]),
        )


def save(job: Job, report: Report, model: str, items: list[Job]) -> None:
    store = job["store_id"]
    rejected = len(report.errors)
    total = len(report.accepted) + rejected
    passed = rejected * 100 <= total * 2
    with connect("loader") as db:
        db.execute("SELECT set_config('app.store',%s,true)", (str(store),))
        if not db.execute(
            "SELECT 1 FROM shop.imports WHERE job_id=%s AND attempts=%s AND state='running' FOR UPDATE",
            (job["job_id"], job["attempts"]),
        ).fetchone():
            return
        version = db.execute(
            """INSERT INTO shop.versions(store_id,digest,received,rejected,approved,encoder)
        VALUES(%s,%s,%s,%s,%s,%s) RETURNING version_id""",
            (store, job["digest"], total, rejected, passed, model),
        ).fetchall()[0]["version_id"]
        db.execute(
            """INSERT INTO shop.rejects SELECT %s,%s,line,reason
        FROM jsonb_to_recordset(%s) AS r(line int,reason text)""",
            (store, version, Jsonb(report.errors)),
        )
        if passed:
            db.execute(
                """INSERT INTO shop.variants SELECT %s,sku FROM jsonb_to_recordset(%s) AS r(sku text)
            ORDER BY sku ON CONFLICT DO NOTHING""",
                (store, Jsonb(report.accepted)),
            )
            db.execute(
                """INSERT INTO shop.items(store_id,version_id,sku,title,category,ram_gb,weight_g,path,embedding)
            SELECT %s,%s,sku,title,'Ноутбуки',ram_gb,weight_g,path,
            coalesce(embedding,%s)::vector FROM jsonb_to_recordset(%s)
            AS r(sku text,title text,ram_gb int,weight_g int,path text,embedding text)""",
                (store, version, json.dumps(vector("", "fixture")), Jsonb(items)),
            )
        db.execute(
            """UPDATE shop.imports SET state=%s,version_id=%s,message=%s,payload=NULL,
        headers=%s,preview=%s,errors=%s,offers=%s WHERE job_id=%s""",
            (
                "ready" if passed else "blocked",
                version,
                "" if passed else "Доля ошибок выше 2 %. Исправьте файл.",
                Jsonb(report.headers),
                Jsonb(report.preview),
                Jsonb(report.errors),
                Jsonb(report.accepted if passed else []),
                job["job_id"],
            ),
        )


def process(job: Job) -> None:
    with connect("loader") as db:
        db.execute("SELECT set_config('app.store',%s,true)", (str(job["store_id"]),))
        store = db.execute("""SELECT host,coalesce(encoder,'fixture') AS model
         FROM shop.stores s LEFT JOIN shop.versions v ON (s.store_id,s.live_version)=(v.store_id,v.version_id)""").fetchall()[
            0
        ]
    report = parse(job["payload"], job["format"], store["host"], job["mapping"], datetime.now(UTC))
    items = report.accepted
    model = job["encoder_request"] or store["model"]
    if model != "fixture" and len(report.errors) * 49 <= len(items):
        items = []
        for i, row in enumerate(report.accepted):
            if i % 2 == 0:
                HEARTBEAT.touch()
                with connect("loader") as db:
                    if not db.execute(
                        """UPDATE shop.imports SET available_at=now()+interval '2 minutes'
                    WHERE job_id=%s AND attempts=%s AND state='running'""",
                        (job["job_id"], job["attempts"]),
                    ).rowcount:
                        return
            items.append(
                {
                    **row,
                    "embedding": json.dumps(
                        document(row["title"], row["ram_gb"], row["weight_g"], model)
                    ),
                }
            )
    save(job, report, model, items)


def run() -> None:
    while True:
        HEARTBEAT.touch()
        try:
            job = claim()
            if job is None:
                time.sleep(1)
                continue
            try:
                process(job)
            except InvalidFile as exc:
                mark(job, str(exc), False)
            except Exception as exc:
                print("Ошибка проверки", job["job_id"], type(exc).__name__, flush=True)
                mark(job, "Ошибка хранилища или кодировщика. Повторите проверку.", True)
        except psycopg.Error as exc:
            print("Очередь временно недоступна", type(exc).__name__, flush=True)
            time.sleep(4)


if __name__ == "__main__":
    run()
