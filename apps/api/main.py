"""Локальный HTTP-сервис поиска и приёма аналитики."""

import secrets
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

import psycopg
import redis
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AwareDatetime, BaseModel, ConfigDict

from apps.api.analytics import router as analytics_router
from apps.api.catalog import router as catalog_router
from apps.api.commerce import cors
from apps.api.commerce import router as commerce_router
from apps.api.consultant import router as consultant_router
from apps.api.dialogs import router as dialogs_router
from apps.api.measurement import FUNNEL
from apps.api.measurement import router as metrics_router
from apps.api.office import DB, authorized, protect, router
from apps.api.ranking import Recommendations, Search, Selection, rank
from packages.core.runtime import STORE, connect, scope, secret

app = FastAPI(title="Помощник покупателя", version="0.11.0", docs_url=None, redoc_url=None)
app.middleware("http")(cors)
app.include_router(commerce_router)
app.include_router(router)
app.include_router(catalog_router)
app.include_router(consultant_router)
app.include_router(dialogs_router)
app.include_router(metrics_router)
app.include_router(analytics_router)
office_dir = Path(__file__).resolve().parents[1] / "office"
app.mount("/embed", StaticFiles(directory=office_dir.parent / "embed"), name="embed")
app.mount("/office", StaticFiles(directory=office_dir, html=True), name="office")


@app.get("/consultant/", include_in_schema=False)
def storefront() -> FileResponse:
    return FileResponse(office_dir.parent / "web" / "consultant.html")


@app.get("/consultant/{asset}", include_in_schema=False)
def client_asset(asset: str) -> FileResponse:
    if asset not in {
        "style.css",
        "ui.js",
        "consultant.css",
        "consultant.js",
        "consultant-profile.js",
    }:
        raise HTTPException(404, "Файл не найден.")
    return FileResponse(office_dir.parent / "web" / asset)


@app.exception_handler(redis.RedisError)
async def cache_error(request: Request, exc: redis.RedisError) -> JSONResponse:
    return error(503, "Хранилище сеансов недоступно. Повторите позже.")


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(office_dir / "index.html")


@app.middleware("http")
async def headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'; img-src 'self' data:"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


Auth = Annotated[str, Header()]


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
    with connect("office") as cabinet:
        cabinet.execute("SELECT 1 FROM shop.sessions LIMIT 1")
    try:
        with redis.Redis(host="redis", socket_connect_timeout=2, socket_timeout=2) as client:
            client.ping()
    except redis.RedisError as exc:
        raise HTTPException(503, "Кеш недоступен.") from exc
    return {"status": "готов"}


@contextmanager
def buyer() -> Iterator[DB]:
    with connect("api") as db:
        scope(db)
        yield db


@app.post(
    "/api/v1/search", response_model=Selection, summary="Найти предложения с учётом ограничений"
)
def search(item: Search, authorization: Auth = "") -> dict[str, object]:
    auth(authorization, "token")
    return rank(item, buyer)


@app.post(
    "/api/v1/recommendations",
    response_model=Selection,
    summary="Подобрать товары по предпочтениям и контексту карточки",
)
def recommend(item: Recommendations, authorization: Auth = "") -> dict[str, object]:
    auth(authorization, "token")
    return rank(item, buyer)


@app.post(
    "/api/v1/office/stores/{sid}/search",
    dependencies=[Depends(protect)],
    response_model=Selection,
    summary="Проверить подбор в своём магазине",
)
def preview(sid: UUID, item: Recommendations, request: Request) -> dict[str, object]:
    @contextmanager
    def session() -> Iterator[DB]:
        with authorized(request, sid, ("catalog", "owner")) as (db, _):
            yield db

    return rank(item, session)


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
    if result == "new":
        FUNNEL.labels(item.kind).inc()
    return {"event_id": item.event_id, "duplicate": result == "duplicate"}
