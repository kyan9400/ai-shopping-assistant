"""Загрузка, предпросмотр, явная публикация и синхронизация предложений."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, Field, model_validator
from starlette.concurrency import run_in_threadpool

from apps.api.office import DB, Form, audit, authorized, protect
from packages.core.catalog import FIELDS, MAX_FILE
from packages.core.runtime import MULTI

router = APIRouter(
    prefix="/api/v1/office/stores/{sid}", dependencies=[Depends(protect)], tags=["Каталог"]
)
EDIT = ("owner", "catalog")
Row = dict[str, Any]
COLUMNS = """j.job_id,j.format,j.state,j.message,j.created_at,j.attempts,j.version_id,
       j.payload IS NOT NULL AND j.state='failed' AS retryable,v.received,v.rejected,v.encoder"""


def check_user(request: Request, sid: UUID) -> None:
    with authorized(request, sid, EDIT):
        pass


def enqueue(
    request: Request, sid: UUID, fmt: str, raw: bytes, mapping: dict[str, str], multilingual: bool
) -> Row:
    key = hashlib.sha256(
        json.dumps(
            [fmt, mapping, MULTI] if multilingual else [fmt, mapping], sort_keys=True
        ).encode()
        + raw
    ).hexdigest()
    with authorized(request, sid, EDIT) as (db, actor):
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,1))", (str(sid),))
        existing = db.execute("SELECT job_id FROM shop.imports WHERE digest=%s", (key,)).fetchone()
        if existing:
            return {"job_id": existing["job_id"], "duplicate": True}
        if (
            db.execute(
                "SELECT count(*) n FROM shop.imports WHERE state IN ('queued','running')"
            ).fetchall()[0]["n"]
            >= 5
        ):
            raise HTTPException(429, "Дождитесь завершения предыдущих проверок.")
        job = uuid4()
        db.execute(
            """INSERT INTO shop.imports(store_id,actor_id,job_id,digest,format,payload,mapping,encoder_request)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                sid,
                actor["actor_id"],
                job,
                key,
                fmt,
                raw,
                Jsonb(mapping),
                MULTI if multilingual else None,
            ),
        )
        audit(db, sid, actor, "Файл отправлен на проверку", str(job))
        return {"job_id": job, "duplicate": False}


@router.post(
    "/imports",
    status_code=202,
    summary="Загрузить файл целиком в теле запроса",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def upload(
    sid: UUID,
    request: Request,
    fmt: Literal["csv", "xlsx", "yml"],
    multilingual: bool = False,
    columns: Annotated[str, Query(max_length=1800)] = "{}",
) -> Row:
    if request.headers.get("content-type", "").split(";")[0] != "application/octet-stream":
        raise HTTPException(415, "Отправьте файл как application/octet-stream.")
    try:
        mapping = json.loads(columns)
        if (
            not isinstance(mapping, dict)
            or any(
                k not in FIELDS or not isinstance(v, str) or not v.strip() or len(v) > 96
                for k, v in mapping.items()
            )
            or (fmt == "yml" and mapping)
        ):
            raise ValueError
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, "Проверьте соответствие столбцов.") from exc
    await run_in_threadpool(check_user, request, sid)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_FILE:
            raise HTTPException(413, "Допускается файл до 4 МБ.")
        raw.extend(chunk)
    if not raw:
        raise HTTPException(422, "Файл пуст.")
    return await run_in_threadpool(enqueue, request, sid, fmt, bytes(raw), mapping, multilingual)


@router.get("/imports", summary="Проверки и версии магазина")
def history(sid: UUID, request: Request) -> Row:
    with authorized(request, sid, EDIT) as (db, _):
        jobs = db.execute(
            "SELECT "
            + COLUMNS
            + """ FROM shop.imports j LEFT JOIN shop.versions v USING(store_id,version_id)
         ORDER BY j.created_at DESC LIMIT 25"""
        ).fetchall()
        versions = db.execute("""SELECT version_id,received,rejected,created_at,encoder FROM shop.versions
         WHERE approved ORDER BY version_id DESC LIMIT 100""").fetchall()
        return {"jobs": jobs, "versions": versions, "active": active(db)}


def active(db: DB) -> int | None:
    value: int | None = db.execute("SELECT live_version FROM shop.stores").fetchall()[0][
        "live_version"
    ]
    return value


@router.get("/imports/{job}", summary="Первые десять строк и полный отчёт об ошибках")
def report(sid: UUID, job: UUID, request: Request) -> Row:
    with authorized(request, sid, EDIT) as (db, _):
        row = db.execute(
            "SELECT "
            + COLUMNS
            + """,j.preview,j.errors,j.headers,j.mapping FROM shop.imports j
         LEFT JOIN shop.versions v USING(store_id,version_id) WHERE j.job_id=%s""",
            (job,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Загрузка не найдена.")
        return {**row, "active": active(db)}


@router.post("/imports/{job}/retry", status_code=202, summary="Повторить после сбоя сервиса")
def retry(sid: UUID, job: UUID, request: Request) -> Row:
    with authorized(request, sid, EDIT) as (db, actor):
        if not db.execute(
            """UPDATE shop.imports SET state='queued',attempts=0,message='',available_at=now()
         WHERE job_id=%s AND state='failed' AND payload IS NOT NULL""",
            (job,),
        ).rowcount:
            raise HTTPException(409, "Нужен новый файл или проверка уже идёт.")
        audit(db, sid, actor, "Повтор проверки", str(job))
        return {"job_id": job}


class Release(Form):
    previous: int | None = Field(ge=1)


def sync(db: DB, rows: list[Row]) -> Row:
    result = db.execute(
        """WITH incoming AS MATERIALIZED (
        SELECT sku,price_minor,stock,confirmed_at FROM jsonb_to_recordset(%s)
        AS x(sku text,price_minor bigint,stock int,confirmed_at timestamptz)
    ), applied AS MATERIALIZED (
        SELECT x.sku,shop.apply_offer(x.sku,x.price_minor,x.stock,x.confirmed_at) ok
        FROM incoming x JOIN shop.items i USING(sku)
        WHERE i.store_id=current_setting('app.store')::uuid AND i.version_id=(SELECT live_version FROM shop.stores)
        ORDER BY x.sku
    ) SELECT sku,ok FROM applied""",
        (Jsonb(rows),),
    ).fetchall()
    if len(result) != len(rows):
        raise HTTPException(422, "В пакете есть артикул вне текущей версии. Изменения отменены.")
    return {
        "updated": sum(bool(r["ok"]) for r in result),
        "ignored": [r["sku"] for r in result if not r["ok"]],
    }


@router.post("/versions/{version}/publish", summary="Опубликовать или восстановить версию")
def publish(sid: UUID, version: int, body: Release, request: Request) -> Row:
    with authorized(request, sid, EDIT) as (db, actor):
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,2))", (str(sid),))
        if not 1 <= version <= 2**63 - 1:
            raise HTTPException(422, "Проверьте номер версии.")
        if active(db) == version:
            return {"active": version, "updated": 0, "ignored": []}
        if active(db) != body.previous:
            raise HTTPException(409, "Активная версия изменилась. Обновите список.")
        row = db.execute(
            """SELECT j.offers FROM shop.versions v LEFT JOIN shop.imports j USING(store_id,version_id)
          WHERE v.version_id=%s AND approved AND (j.state='ready' OR j.job_id IS NULL)""",
            (version,),
        ).fetchone()
        if not row:
            raise HTTPException(409, "Эту версию нельзя опубликовать.")
        if not db.execute(
            "SELECT shop.activate_catalog(%s,%s) AS ok", (version, body.previous)
        ).fetchall()[0]["ok"]:
            raise HTTPException(409, "Обновите список версий.")
        counts = sync(db, row["offers"] or [])
        audit(db, sid, actor, "Опубликован каталог", f"{body.previous or '—'} → {version}")
        return {"active": version, **counts}


class Change(Form):
    sku: str = Field(pattern=r"^[A-Za-zА-Яа-яЁё0-9_.-]{1,80}$")
    price_minor: int = Field(strict=True, ge=1, le=99999999999)
    stock: int = Field(strict=True, ge=0, le=999999)
    confirmed_at: AwareDatetime


class Batch(Form):
    changes: list[Change] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def check(self) -> "Batch":
        if len({r.sku for r in self.changes}) != len(self.changes) or any(
            r.confirmed_at > datetime.now(UTC) for r in self.changes
        ):
            raise ValueError("Повтор артикула или дата из будущего.")
        return self


@router.post("/offers/sync", summary="Обновить цены и остатки по времени источника")
def synchronize(sid: UUID, body: Batch, request: Request) -> Row:
    with authorized(request, sid, EDIT) as (db, actor):
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,2))", (str(sid),))
        counts = sync(db, [item.model_dump(mode="json") for item in body.changes])
        audit(db, sid, actor, "Синхронизация предложений", str(counts["updated"]))
        return counts
