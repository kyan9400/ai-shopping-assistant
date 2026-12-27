"""Локальный HTTP-сервис поиска и приёма аналитики."""

import json
import secrets
from typing import Annotated, Literal
from uuid import UUID, uuid4

import psycopg
import redis
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from packages.core.runtime import STORE, connect, scope, secret, vector

app = FastAPI(title="Помощник покупателя", version="0.3.0", docs_url=None, redoc_url=None)
Auth = Annotated[str, Header()]
Number = Annotated[int, Field(strict=True, ge=1, le=9223372036854775807)]
Measure = Annotated[int, Field(strict=True, ge=1, le=2147483647)]


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=500)
    max_price_minor: Number | None = None
    min_ram_gb: Measure | None = None
    max_weight_g: Measure | None = None


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    store_id: UUID
    session_id: UUID
    event_id: UUID
    kind: Literal["search", "shown", "click", "cart"]
    cohort: Literal["A", "B", "C"]
    occurred_at: AwareDatetime


def auth(header: str, name: str) -> None:
    if not secrets.compare_digest(header.encode(), ("Bearer " + secret(name)).encode()):
        raise HTTPException(401, "Нужен действующий токен.")


def error(code: int, message: str) -> JSONResponse:
    return JSONResponse(
        {"trace_id": str(uuid4()), "code": str(code), "message": message}, status_code=code
    )


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    return error(exc.status_code, str(exc.detail))


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
    return error(422, "Проверьте значения полей и типы данных.")


@app.exception_handler(psycopg.Error)
async def database_error(request: Request, exc: psycopg.Error) -> JSONResponse:
    return error(503, "Хранилище временно недоступно.")


@app.get("/live", summary="Проверить процесс")
def live() -> dict[str, str]:
    return {"status": "работает"}


@app.get("/ready", summary="Проверить готовность базы и кеша")
def ready() -> dict[str, str]:
    with connect("api") as db:
        scope(db)
        db.execute("SELECT 'shop.record_event(uuid,uuid,text,text,timestamptz)'::regprocedure")
        db.execute("SELECT 1 FROM shop.stores LIMIT 1")
    try:
        with redis.Redis(host="redis", socket_connect_timeout=2, socket_timeout=2) as client:
            client.ping()
    except redis.RedisError as exc:
        raise HTTPException(503, "Кеш недоступен.") from exc
    return {"status": "готов"}


@app.post("/api/v1/search", summary="Подобрать товары")
def search(item: Search, authorization: Auth = "") -> dict[str, object]:
    auth(authorization, "token")
    with connect("api") as db:
        scope(db)
        row = db.execute("""SELECT encoder FROM shop.stores s JOIN shop.versions v
         ON (s.store_id,s.live_version)=(v.store_id,v.version_id) WHERE approved""").fetchone()
    if not row:
        raise HTTPException(503, "Загрузите учебный каталог.")
    model = row["encoder"]
    try:
        embedding = vector(item.query, model)
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(503, "Кодировщик недоступен.") from exc
    with connect("api") as db:
        scope(db)
        items = db.execute(
            """SELECT sku,title,price_minor,weight_g,ram_gb,confirmed_at,version_id AS version,path
        FROM shop.search(%s,%s::vector,%s,%s,%s,%s) LIMIT 5""",
            (
                item.query,
                json.dumps(embedding),
                model,
                item.max_price_minor,
                item.min_ram_gb,
                item.max_weight_g,
            ),
        ).fetchall()
    return {
        "items": items,
        "mode": "search" if items else "empty",
        "message": "Подборка готова." if items else "Подходящих предложений нет.",
    }


@app.post("/api/v1/events", summary="Принять событие магазина")
def event(item: Event, authorization: Auth = "") -> dict[str, object]:
    auth(authorization, "connector")
    if item.store_id != STORE:
        raise HTTPException(403, "Доступ запрещён.")
    with connect("api") as db:
        scope(db)
        result = db.execute(
            "SELECT shop.record_event(%s,%s,%s,%s,%s) AS outcome",
            (item.event_id, item.session_id, item.kind, item.cohort, item.occurred_at),
        ).fetchall()[0]["outcome"]
        if result == "conflict":
            raise HTTPException(409, "Этот код события уже занят.")
    return {"event_id": item.event_id, "duplicate": result == "duplicate"}
