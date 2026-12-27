"""Доставка с арендой задачи, повтором и обязательным подтверждением."""

import json
import time
from pathlib import Path
from uuid import UUID

import httpx
import psycopg
from pydantic import ValidationError

from apps.api.consultant import current
from packages.core.commerce import Connection, Data, Receipt, settings, sign
from packages.core.runtime import connect, scope


def claim(store: UUID) -> Data | None:
    with connect("worker") as db:
        scope(db, store)
        return db.execute("""UPDATE shop.deliveries SET state='sending',attempts=attempts+1,
          next_try=now()+interval '60 seconds',message='Отправка'
          WHERE id=(SELECT id FROM shop.deliveries WHERE state IN ('queued','sending')
          AND next_try<=now() ORDER BY next_try FOR UPDATE SKIP LOCKED LIMIT 1)
          RETURNING *""").fetchone()


def send(job: Data, cfg: Connection) -> tuple[str, str | None, bool]:
    payload = job["payload"]
    if job["kind"] == "cart":
        rows = current([payload["sku"]], job["store_id"], payload["quantity"])
        if not rows or any(rows[0][k] != payload[k] for k in ("price_minor", "version")):
            return "Проверьте цену и наличие заново.", None, False
    body = {k: job[k] for k in ("id", "store_id", "kind", "subject", "session_id", "payload")}
    raw = json.dumps(body, ensure_ascii=False, default=str, separators=(",", ":")).encode()
    stamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "Idempotency-Key": str(job["id"]),
        "X-Shop-Time": stamp,
        "X-Shop-Signature": sign(cfg.outbound, stamp, raw),
    }
    try:
        with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
            response = client.post(
                cfg.cart if job["kind"] == "cart" else cfg.crm, content=raw, headers=headers
            )
        if response.status_code not in (200, 201):
            again = response.status_code >= 500 or response.status_code in (408, 429)
            return "Сервис не подтвердил операцию.", None, again
        receipt = Receipt.model_validate_json(response.content)
        if receipt.id != job["id"]:
            return "Неверное подтверждение.", None, False
        return (
            "Товар добавлен" if job["kind"] == "cart" else "Обращение принято",
            receipt.reference,
            False,
        )
    except (httpx.HTTPError, ValidationError):
        return "Нет подтверждения от сервиса.", None, True


def process(store: UUID, cfg: Connection) -> bool:
    job = claim(store)
    if not job:
        return False
    message, ref, again = send(job, cfg)
    retry = again and job["attempts"] < 5
    status = "done" if ref else "queued" if retry else "failed"
    with connect("worker") as db:
        scope(db, store)
        result = db.execute(
            """UPDATE shop.deliveries SET state=%s,remote_id=%s,message=%s,
            next_try=now()+make_interval(secs=>%s) WHERE id=%s AND attempts=%s AND state='sending'""",
            (status, ref, message, 2 ** min(6, job["attempts"]), job["id"], job["attempts"]),
        )
        if result.rowcount and ref and job["kind"] == "cart":
            db.execute(
                "SELECT shop.record_event(%s,%s,'cart','C',clock_timestamp())",
                (job["id"], job["session_id"]),
            )
    return True


if __name__ == "__main__":
    while True:
        work = False
        for sid, connection in settings().items():
            try:
                work = process(sid, connection) or work
            except psycopg.Error:
                print("База временно недоступна. Доставка отложена.", flush=True)
        Path("/tmp/delivery").touch()
        if not work:
            time.sleep(1)
