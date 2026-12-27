"""Консультации витрины demo.example. Контекст не содержит сообщений покупателя."""

import asyncio
import json
import re
import secrets
from collections.abc import AsyncGenerator, Iterator
from contextlib import aclosing, contextmanager
from time import monotonic
from typing import Any
from uuid import UUID

import httpx
import psycopg
import redis
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from apps.api.measurement import identify, measured, record
from apps.api.office import DB, LIMIT_SCRIPT, Form, digest, protect
from apps.api.ranking import Search, Sku, interpret, rank
from packages.core.consultant import Fact, bounded, evidence, money
from packages.core.runtime import STORE, connect, scope

PREFIX = "/api/v1/consult"
COOKIE = "shop_consult"
TTL = 1800
router = APIRouter(prefix=PREFIX, dependencies=[Depends(protect)], tags=["Консультант"])
Data = dict[str, Any]
slots = asyncio.Semaphore(2)


class Turn(Form):
    text: str = Field(min_length=1, max_length=500, pattern=r"\S")


class Check(Form):
    sku: Sku
    version: int = Field(strict=True, ge=1, le=9223372036854775807)
    price_minor: int = Field(strict=True, ge=1, le=9223372036854775807)


def cache() -> redis.Redis:
    return redis.Redis(
        host="redis", decode_responses=True, socket_timeout=1, socket_connect_timeout=1
    )


def key(token: str) -> str:
    return f"consult:{STORE}:" + digest(token)


def throttle(request: Request, bucket: str = "") -> None:
    with cache() as client:
        ip = request.client.host if request.client else "unknown"
        if int(str(client.eval(LIMIT_SCRIPT, 1, "consult:limit:" + digest(bucket or ip)))) > 60:
            raise HTTPException(429, "Слишком много запросов. Повторите через пять минут.")


def context_cookie(request: Request) -> str:
    return "shop_trial_context" if request.headers.get("x-shop-experiment") == "1" else COOKIE


def context(request: Request) -> tuple[str, Data]:
    throttle(request)
    with cache() as client:
        token = request.cookies.get(context_cookie(request), "")
        previous = client.get(key(token)) if token else None
        if previous:
            return token, json.loads(str(previous))
        token = secrets.token_urlsafe(32)
        client.set(key(token), "{}", ex=TTL)
        return token, {}


def remember(token: str, state: Data) -> bool:
    with cache() as client:
        return bool(client.set(key(token), json.dumps(state), ex=TTL, xx=True))


@contextmanager
def demo(store: UUID = STORE) -> Iterator[DB]:
    with connect("api") as db:
        scope(db, store)
        if not db.execute(
            "SELECT 1 FROM shop.stores WHERE store_id=%s AND (%s OR host='demo.example')",
            (store, store != STORE),
        ).fetchone():
            raise HTTPException(404, "Учебный магазин не подключён.")
        yield db


def current(skus: list[str], store: UUID = STORE, quantity: int = 1) -> list[Data]:
    with demo(store) as db:
        return db.execute(
            """SELECT i.sku,i.title,i.weight_g,i.ram_gb,i.version_id AS version,
          o.price_minor,o.confirmed_at,i.path,true AS available
          FROM shop.items i JOIN shop.offers o USING(store_id,sku)
          JOIN shop.stores s ON (s.store_id,s.live_version)=(i.store_id,i.version_id)
          JOIN shop.versions v ON (i.store_id,i.version_id)=(v.store_id,v.version_id)
          WHERE v.approved AND o.stock>=%s AND o.confirmed_at BETWEEN statement_timestamp()-interval '15 minutes' AND statement_timestamp()
          AND i.sku=ANY(%s::text[]) ORDER BY array_position(%s::text[],i.sku)""",
            (quantity, skus, skus),
        ).fetchall()


def unchanged(items: list[Data], store: UUID = STORE) -> bool:
    rows = current([x["sku"] for x in items], store)
    return len(items) == len(rows) and all(
        all(x[k] == y[k] for k in ("sku", "version", "price_minor", "confirmed_at"))
        for x, y in zip(items, rows, strict=True)
    )


def merge(text: str, previous: Data) -> Search:
    parsed = interpret(Search(query=text))
    data = parsed.model_dump()
    for field in ("max_price_minor", "max_weight_g", "min_ram_gb", "priority"):
        if data[field] in (None, "balanced") and field in previous:
            data[field] = previous[field]
    return Search(**data)


def retrieve(text: str, state: Data, compare: bool) -> Data:
    store = state.get("store", STORE)
    if compare:
        refs = state.get("refs", [])[:2]
        if len(refs) < 2:
            raise HTTPException(422, "Сначала подберите хотя бы два ноутбука.")
        rows = current([r["sku"] for r in refs], store)
        if len(rows) != 2 or any(
            x["version"] != state["version"] or x["price_minor"] != r["price_minor"]
            for x, r in zip(rows, refs, strict=True)
        ):
            raise HTTPException(409, "Подборка изменилась. Выполните поиск ещё раз.")
        return {
            "items": rows,
            "filters": state["filters"],
            "version": state["version"],
            "channel": "catalog",
        }
    args = merge(text, state.get("filters", {}))
    args.favorites = state.get("favorites", [])
    return rank(args, lambda: demo(store), lexical_only=state.get("variant") == "A")


def event(kind: str, **data: Any) -> str:
    return (
        "event: " + kind + "\ndata: " + json.dumps(data, ensure_ascii=False, default=str) + "\n\n"
    )


def answer(f: Fact, items: list[Data]) -> str:
    return event(
        "answer",
        text=f.text,
        citations=[
            {
                "number": i,
                "sku": items[i - 1]["sku"],
                "version": items[i - 1]["version"],
                "confirmed_at": items[i - 1]["confirmed_at"],
                "fields": f.fields,
            }
            for i in f.sources
        ],
    )


def cards(items: list[Data]) -> list[Data]:
    return [
        {
            k: x[k]
            for k in (
                "sku",
                "version",
                "title",
                "weight_g",
                "ram_gb",
                "price_minor",
                "confirmed_at",
                "available",
            )
        }
        for x in items
    ]


async def stream(text: str, token: str | None, state: Data) -> AsyncGenerator[str, None]:
    started = monotonic()
    yield event("status", text="Проверяю каталог и наличие…")
    plain = state.get("variant") in ("A", "B")
    compare = not plain and bool(re.search(r"сравни|разниц[ауеы]|чем отличаются", text.lower()))
    result = await run_in_threadpool(retrieve, text, state, compare)
    items = result["items"][:3]
    filters = result["filters"]
    refs = [{"sku": x["sku"], "price_minor": x["price_minor"]} for x in items]
    saved = {"refs": refs, "filters": filters, "version": result["version"]}
    if token is not None and not await run_in_threadpool(remember, token, saved):
        yield event("error", text="Сеанс завершён. Начните новый подбор.")
        return
    yield event(
        "products",
        items=cards(items),
        filters=filters,
        channel=result["channel"],
        version=result["version"],
        personalized=result.get("personalized", False),
    )
    if not items:
        yield event(
            "notice",
            text="Подходящих предложений нет. Попробуйте увеличить бюджет или изменить ограничения.",
        )
        yield event("done", mode="empty")
        return
    if plain:
        yield event("done", mode="search")
        return
    facts = evidence(items, filters.get("max_price_minor"))
    if re.search(
        r"батар|автоном|заряд|гарант|достав|процессор|ядр|экран|диспле|видеокарт|ssd|накопител|скидк|цвет|диагонал|частот|операционн|аккумулятор|battery|gpu|cpu",
        text.lower(),
    ):
        yield event(
            "notice",
            text="Такой характеристики нет в проверенных полях. Могу подтвердить только цену, наличие, память и вес.",
        )
        yield event("done", mode="unknown")
        return
    if compare:
        facts = {k: f for k, f in facts.items() if len(f.sources) == 2}
    else:
        yield answer(facts.pop("Цена1"), items)
    sent: set[str] = set()
    model_ok = False
    if result["channel"] != "fallback":
        yield event("status", text="Выбираю важные для вас отличия…")
        try:
            async with asyncio.timeout(max(0.1, 7.2 - (monotonic() - started))):
                async with slots:
                    async with aclosing(bounded(text, facts, 7.0)) as plan:
                        async for name in plan:
                            if name in sent:
                                continue
                            if not await run_in_threadpool(
                                unchanged, items, state.get("store", STORE)
                            ):
                                yield event(
                                    "error", text="Цена или наличие изменились. Обновите подборку."
                                )
                                return
                            sent.add(name)
                            yield answer(facts[name], items)
                        model_ok = True
        except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError):
            model_ok = False
    if not model_ok:
        yield event(
            "notice",
            text="Модель недоступна или её ответ не прошёл проверку. Показываю данные каталога.",
        )
    required = ["Стоимость", "Вес", "Память"] if compare else ["Данные1"]
    for name in required:
        if name not in sent:
            if not await run_in_threadpool(unchanged, items, state.get("store", STORE)):
                yield event("error", text="Предложения изменились. Повторите поиск.")
                return
            yield answer(facts[name], items)
    yield event("done", mode="llm" if model_ok else "catalog")


async def safe_stream(text: str, token: str | None, state: Data) -> AsyncGenerator[str, None]:
    try:
        async with aclosing(stream(text, token, state)) as source:
            async for chunk in source:
                yield chunk
    except HTTPException as exc:
        yield event("error", text=exc.detail)
    except (psycopg.Error, redis.RedisError):
        yield event("error", text="Не удалось проверить данные. Повторите запрос позже.")


@router.post(
    "",
    summary="Ответ с подтверждениями из каталога",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
def consult(data: Turn, request: Request) -> StreamingResponse:
    token, state = context(request)
    visit = identify(request)
    if visit and visit.visitor:
        if visit.group != "C":
            state = {}
        state["variant"] = visit.group
    res = measured(safe_stream(data.text.strip(), token, state), visit, request)
    res.set_cookie(
        context_cookie(request),
        token,
        max_age=TTL,
        path=PREFIX,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return res


@router.delete("", summary="Забыть подборку и ограничения")
def forget(request: Request, response: Response) -> Data:
    with cache() as client:
        client.delete(key(request.cookies.get(context_cookie(request), "")))
    response.delete_cookie(context_cookie(request), path=PREFIX)
    return {"ok": True}


@router.post("/check", summary="Проверить цену перед открытием карточки")
def check(data: Check, request: Request) -> Data:
    _, state = context(request)
    result = verify(data, state)
    record(identify(request), "click")
    return result


def verify(data: Check, state: Data) -> Data:
    if state.get("version") != data.version or {
        "sku": data.sku,
        "price_minor": data.price_minor,
    } not in state.get("refs", []):
        raise HTTPException(409, "Обновите подборку перед переходом.")
    rows = current([data.sku])
    if not rows or rows[0]["version"] != data.version:
        raise HTTPException(409, "Товар недоступен или версия изменилась. Обновите подборку.")
    row = rows[0]
    if row["price_minor"] != data.price_minor:
        cap = state["filters"].get("max_price_minor")
        suffix = " Цена выше вашего бюджета." if cap and row["price_minor"] > cap else ""
        raise HTTPException(
            409,
            "Цена изменилась. Теперь "
            + money(row["price_minor"])
            + "."
            + suffix
            + " Обновите подборку.",
        )
    return {**cards(rows)[0], "url": "https://demo.example" + row["path"]}
