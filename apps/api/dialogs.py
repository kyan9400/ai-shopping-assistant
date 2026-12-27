"""Персональная витрина. История сохраняется только после создания профиля."""

import json
import secrets
from collections.abc import AsyncGenerator, Iterator
from contextlib import aclosing, contextmanager
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from psycopg import Error
from psycopg.types.json import Jsonb
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from apps.api.consultant import (
    PREFIX,
    Check,
    Data,
    Turn,
    current,
    demo,
    event,
    safe_stream,
    throttle,
    verify,
)
from apps.api.measurement import identify, measured, record
from apps.api.office import DB, Form, audit, authorized, digest, protect
from apps.api.ranking import Measure, Sku
from packages.core.runtime import STORE

router = APIRouter(dependencies=[Depends(protect)], tags=["Диалоги"])
PROFILE = PREFIX + "/profile"
CHATS = PREFIX + "/chats"
QUEUE = "/api/v1/office/stores/{sid}/support"
COOKIE = "shop_customer"

LIMIT = 60


class Profile(Form):
    name: str = Field(min_length=1, max_length=40, pattern=r"\S")
    max_price_minor: int | None = Field(default=None, strict=True, ge=1, le=99999999999)
    min_ram_gb: Measure | None = None
    max_weight_g: Measure | None = None
    priority: Literal["balanced", "light", "budget", "memory"] = "balanced"
    use_favorites: bool = Field(default=False, strict=True)


class Revision(Form):
    revision: int = Field(strict=True, ge=0)


class Message(Revision, Turn):
    pass


class Rating(Form):
    vote: Literal["up", "down", "none"]
    comment: str = Field(max_length=300, default="")


class Transfer(Revision):
    share: bool = Field(strict=True)


class Favorite(Form):
    sku: Sku
    selected: bool = Field(strict=True)


def customer(request: Request) -> str:
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Создайте профиль для сохранения диалогов.")
    return digest(token)


@contextmanager
def personal(key: str, create: bool = False) -> Iterator[tuple[DB, Data]]:
    with demo() as db:
        db.execute("SELECT set_config('app.customer',%s,true)", (key,))
        row = db.execute(
            "SELECT profile,favorites FROM shop.customers WHERE expires_at>now() FOR UPDATE"
        ).fetchone()
        if not row and not create:
            raise HTTPException(401, "Профиль недоступен. Обновите страницу.")
        yield db, row or {}


def message(kind: str, **data: Any) -> Data:
    return {"id": str(uuid4()), "at": datetime.now(UTC).isoformat(), "kind": kind, **data}


def load(db: DB, cid: UUID, rev: int | None = None) -> Data:
    row = db.execute(
        "SELECT id,title,status,agent,updated,revision,messages FROM shop.dialogs WHERE id=%s FOR UPDATE",
        (cid,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Диалог недоступен.")
    if rev is not None and row["revision"] != rev:
        raise HTTPException(409, "Диалог уже изменён. Откройте его заново.")
    return row


def append(db: DB, row: Data, m: Data) -> None:
    if len(row["messages"]) >= LIMIT:
        raise HTTPException(409, "Диалог заполнен. Создайте новый.")
    db.execute(
        """UPDATE shop.dialogs SET messages=messages||%s,updated=now(),
    revision=revision+1 WHERE id=%s""",
        (Jsonb([m]), row["id"]),
    )
    if not row["messages"] and m["kind"] != "operator":
        db.execute("UPDATE shop.dialogs SET title=%s WHERE id=%s", (m["text"][:65], row["id"]))


@router.get(PROFILE, summary="Мой профиль, избранное и история")
def profile(request: Request) -> Data:
    if not request.cookies.get(COOKIE):
        return {}
    with personal(customer(request), True) as (db, row):
        if not row:
            return {}
        row["chats"] = db.execute(
            "SELECT id,title,updated,revision,status FROM shop.dialogs ORDER BY updated DESC"
        ).fetchall()
    rows = current(row["favorites"]) if row["favorites"] else []
    row["available"] = {r["sku"]: r["title"] for r in rows}
    return row


@router.put(PROFILE, summary="Сохранить профиль на этом устройстве")
def save_profile(data: Profile, request: Request, response: Response) -> Data:
    throttle(request)
    token = secrets.token_urlsafe(32)
    key = digest(token)
    if request.cookies.get(COOKIE):
        with personal(customer(request), True) as (db, row):
            if row:
                db.execute("UPDATE shop.customers SET profile=%s", (Jsonb(data.model_dump()),))
                return {"ok": True}
    with personal(key, True) as (db, _):
        db.execute(
            "INSERT INTO shop.customers(store_id,customer,profile) VALUES(%s,%s,%s)",
            (STORE, key, Jsonb(data.model_dump())),
        )
    response.set_cookie(
        COOKIE,
        token,
        max_age=90 * 86400,
        path=PREFIX,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return {"ok": True}


@router.delete(PROFILE, summary="Удалить профиль и все его диалоги")
def erase(request: Request, response: Response) -> Data:
    with personal(customer(request), True) as (db, _):
        db.execute("DELETE FROM shop.customers")
    response.delete_cookie(COOKIE, path=PREFIX)
    return {"ok": True}


@router.put(PROFILE + "/favorite", summary="Изменить избранное")
def favorite(data: Favorite, request: Request) -> Data:
    with personal(customer(request)) as (db, row):
        favorites = [s for s in row["favorites"] if s != data.sku]
        if data.selected:
            if len(favorites) >= 50 or not current([data.sku]):
                raise HTTPException(409, "Товар недоступен или достигнут лимит в 50 товаров.")
            favorites.insert(0, data.sku)
        db.execute("UPDATE shop.customers SET favorites=%s", (favorites,))
    return {"favorites": favorites}


@router.post(CHATS, summary="Начать новый диалог")
def new_chat(request: Request) -> Data:
    key = customer(request)
    cid = uuid4()
    with personal(key) as (db, _):
        if len(db.execute("SELECT id FROM shop.dialogs LIMIT 30").fetchall()) >= 30:
            raise HTTPException(409, "Сохранено 30 диалогов. Удалите один из них.")
        db.execute(
            """INSERT INTO shop.dialogs(store_id,customer,id,expires_at)
            SELECT store_id,customer,%s,expires_at FROM shop.customers WHERE customer=%s""",
            (cid, key),
        )
    return {"id": cid}


@router.get(CHATS + "/{cid}", summary="Открыть переписку")
def history(cid: UUID, request: Request) -> Data:
    with personal(customer(request)) as (db, _):
        row = load(db, cid)
        row.pop("agent")
        return row


@router.delete(CHATS + "/{cid}", summary="Удалить диалог и отозвать передачу")
def remove(cid: UUID, request: Request) -> Data:
    with personal(customer(request)) as (db, _):
        load(db, cid)
        db.execute("DELETE FROM shop.dialogs WHERE id=%s", (cid,))
    return {"ok": True}


def memory(profile: Data, messages: list[Data]) -> Data:
    settings = profile["profile"]
    filters = {
        k: settings[k] for k in ("priority", "max_price_minor", "min_ram_gb", "max_weight_g")
    }
    last: Data = next((m["products"] for m in reversed(messages) if m["kind"] == "bot"), {})
    return {
        "filters": last.get("filters", filters),
        "version": last.get("version"),
        "refs": [{"sku": x["sku"], "price_minor": x["price_minor"]} for x in last.get("items", [])],
        "favorites": profile["favorites"][:5] if settings["use_favorites"] else [],
    }


def persist(key: str, cid: UUID, revision: int, m: Data) -> None:
    with personal(key) as (db, _):
        row = load(db, cid, revision)
        append(db, row, m)


async def generate(key: str, cid: UUID, data: Message, state: Data) -> AsyncGenerator[str, None]:
    m = message("bot", text=data.text.strip(), answers=[])
    try:
        async with aclosing(safe_stream(m["text"], None, state)) as source:
            async for chunk in source:
                name, body = chunk.split("\ndata: ", 1)
                kind = name.removeprefix("event: ")
                content = json.loads(body)
                if kind == "products":
                    m["products"] = content
                if kind in ("answer", "notice"):
                    m["answers"].append(content)
                if kind == "done":
                    m["mode"] = content["mode"]
                    await run_in_threadpool(persist, key, cid, data.revision, m)
                    yield event("done", mode=m["mode"], id=m["id"], revision=data.revision + 1)
                    return
                yield chunk
    except HTTPException as exc:
        yield event("error", text=exc.detail)
    except Error:
        yield event("error", text="Ответ не сохранён. Откройте диалог повторно.")


@router.post(
    CHATS + "/{cid}/turn",
    summary="Получить ответ и сохранить завершённую пару",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
def turn(cid: UUID, data: Message, request: Request) -> StreamingResponse:
    throttle(request)
    key = customer(request)
    with personal(key) as (db, profile):
        row = load(db, cid, data.revision)
        if row["status"] != "bot" or len(row["messages"]) >= LIMIT:
            raise HTTPException(409, "Диалог передан оператору или заполнен.")
        state = memory(profile, row["messages"])
    return measured(generate(key, cid, data, state), identify(request), request)


@router.post(CHATS + "/{cid}/check", summary="Проверить предложение из истории")
def check(cid: UUID, data: Check, request: Request) -> Data:
    throttle(request)
    with personal(customer(request)) as (db, p):
        for m in reversed(load(db, cid)["messages"]):
            if m["kind"] == "bot":
                state = memory(p, [m])
                if (
                    state["version"] == data.version
                    and {"sku": data.sku, "price_minor": data.price_minor} in state["refs"]
                ):
                    result = verify(data, state)
                    record(identify(request), "click")
                    return result
    raise HTTPException(409, "Товар не найден в этом диалоге.")


@router.put(CHATS + "/{cid}/feedback/{mid}", summary="Оценить ответ или отозвать оценку")
def feedback(cid: UUID, mid: UUID, data: Rating, request: Request) -> Data:
    with personal(customer(request)) as (db, _):
        row = load(db, cid)
        for m in row["messages"]:
            if m["id"] == str(mid) and m["kind"] == "bot":
                m["rating"] = None if data.vote == "none" else data.model_dump()
                db.execute(
                    "UPDATE shop.dialogs SET messages=%s WHERE id=%s", (Jsonb(row["messages"]), cid)
                )
                return {"ok": True}
    raise HTTPException(404, "Ответ не найден.")


@router.put(CHATS + "/{cid}/handoff", summary="Передать переписку или вернуться к помощнику")
def transfer(cid: UUID, data: Transfer, request: Request) -> Data:
    with personal(customer(request)) as (db, _):
        row = load(db, cid, data.revision)
        if data.share != (row["status"] == "bot") or (
            data.share and len(row["messages"]) >= LIMIT - 1
        ):
            raise HTTPException(409, "Нельзя сменить режим. Обновите диалог или начните новый.")
        db.execute(
            """UPDATE shop.dialogs SET status=%s,agent=null,revision=revision+1,updated=now()
         WHERE id=%s""",
            ("waiting" if data.share else "bot", cid),
        )
    return {"ok": True}


@router.post(CHATS + "/{cid}/send", summary="Написать оператору")
def send(cid: UUID, data: Message, request: Request) -> Data:
    throttle(request)
    with personal(customer(request)) as (db, _):
        row = load(db, cid, data.revision)
        if row["status"] == "bot" or len(row["messages"]) >= LIMIT - 1:
            raise HTTPException(409, "Отправка недоступна. Обновите диалог.")
        append(db, row, message("user", text=data.text.strip()))
    return {"ok": True}


@router.get(QUEUE, summary="Очередь переданных обращений")
def queue(sid: UUID, request: Request) -> list[Data]:
    with authorized(request, sid) as (db, actor):
        return db.execute(
            """SELECT id,title,status,updated,revision FROM shop.dialogs
        WHERE status='waiting' OR agent=%s ORDER BY updated""",
            (actor["actor_id"],),
        ).fetchall()


@router.get(QUEUE + "/{cid}", summary="Прочитать переданный диалог")
def transcript(sid: UUID, cid: UUID, request: Request) -> Data:
    with authorized(request, sid) as (db, actor):
        row = db.execute(
            """SELECT id,title,revision,status,messages FROM shop.dialogs
        WHERE id=%s AND (status='waiting' OR agent=%s)""",
            (cid, actor["actor_id"]),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Обращение недоступно.")
        return row


@router.post(QUEUE + "/{cid}", summary="Ответить и закрепить обращение за собой")
def reply(sid: UUID, cid: UUID, data: Message, request: Request) -> Data:
    with authorized(request, sid) as (db, actor):
        row = load(db, cid, data.revision)
        if row["agent"] not in (None, actor["actor_id"]):
            raise HTTPException(409, "У обращения другой оператор.")
        db.execute(
            "UPDATE shop.dialogs SET agent=%s,status='active' WHERE id=%s", (actor["actor_id"], cid)
        )
        append(db, row, message("operator", text=data.text.strip()))
        audit(db, sid, actor, "Ответ оператора", str(cid))
    return {"ok": True}


@router.put(QUEUE + "/{cid}/close", summary="Завершить обслуживание")
def finish(sid: UUID, cid: UUID, data: Revision, request: Request) -> Data:
    with authorized(request, sid) as (db, actor):
        row = load(db, cid, data.revision)
        if row["agent"] != actor["actor_id"]:
            raise HTTPException(409, "Обращение не закреплено за вами.")
        result = db.execute(
            "SELECT shop.finish_dialog(%s,%s) AS closed", (cid, data.revision)
        ).fetchone()
        if not result or not result["closed"]:
            raise HTTPException(409, "Диалог изменился. Обновите список.")
        audit(db, sid, actor, "Завершение обслуживания", str(cid))
    return {"ok": True}
