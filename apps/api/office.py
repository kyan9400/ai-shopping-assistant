"""Кабинет сотрудников. Область данных всегда определяется на сервере."""

import hashlib
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from threading import BoundedSemaphore
from typing import Any, Literal
from uuid import UUID, uuid4

import psycopg
import redis
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg.rows import DictRow
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr, field_validator

from packages.core.credentials import matches, normalize, password_hash
from packages.core.runtime import connect

COOKIE = "shop_session"
LIFETIME = 8 * 3600
DUMMY = password_hash(secrets.token_urlsafe(32))
workers = BoundedSemaphore(4)
DB = psycopg.Connection[DictRow]
Role = Literal["owner", "catalog", "analyst"]
ALL = ("owner", "catalog", "analyst")
LIMIT_SCRIPT = """local n=redis.call('INCR',KEYS[1])
if n==1 then redis.call('EXPIRE',KEYS[1],300) end
return n"""


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def protect(request: Request) -> None:
    if request.method == "GET":
        return
    origin = request.headers.get("origin")
    if (
        request.headers.get("x-shop-request") != "1"
        or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
        or (origin is not None and origin != str(request.base_url).rstrip("/"))
    ):
        raise HTTPException(403, "Откройте кабинет на исходном сайте.")


router = APIRouter(
    prefix="/api/v1/office", dependencies=[Depends(protect)], tags=["Кабинет магазина"]
)


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Address(Form):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def clean(cls, v: str) -> str:
        return normalize(v)


class Login(Address):
    password: SecretStr = Field(min_length=1, max_length=128)


class Profile(Form):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    region: str = Field(min_length=1, max_length=70)


class NewStore(Profile):
    host: str = Field(
        max_length=253, pattern=r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
    )


class Membership(Address):
    permission: Role


class Offer(Form):
    price_minor: int = Field(strict=True, ge=1, le=99999999999)
    stock: int = Field(strict=True, ge=0, le=999999)
    confirmed_at: AwareDatetime


def limit(email: str, request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    try:
        with redis.Redis(host="redis", socket_connect_timeout=2, socket_timeout=2) as client:
            for key, cap in (("ip:" + ip, 60), ("email:" + email, 10)):
                count = client.eval(LIMIT_SCRIPT, 1, "office:login:" + digest(key))
                if int(str(count)) > cap:
                    raise HTTPException(429, "Слишком много попыток. Повторите через пять минут.")
    except redis.RedisError as exc:
        raise HTTPException(503, "Вход временно недоступен.") from exc


@router.post("/login", summary="Войти в кабинет")
def login(data: Login, request: Request, response: Response) -> dict[str, bool]:
    limit(data.email, request)
    if not workers.acquire(blocking=False):
        raise HTTPException(429, "Повторите вход позднее.")
    try:
        with connect("office") as db:
            account = db.execute(
                "SELECT actor_id,password_hash FROM shop.accounts WHERE email=%s AND active",
                (data.email,),
            ).fetchone()
            valid = matches(
                account["password_hash"] if account else DUMMY, data.password.get_secret_value()
            )
            if not account or not valid:
                raise HTTPException(401, "Неверный адрес или пароль.")
            token = secrets.token_urlsafe(32)
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (data.email,))
            db.execute(
                "DELETE FROM shop.sessions WHERE expires_at<=now() OR digest=%s",
                (digest(request.cookies.get(COOKIE, "")),),
            )
            created = db.execute(
                """INSERT INTO shop.sessions SELECT %s,actor_id,now()+interval '8 hours'
             FROM shop.accounts WHERE actor_id=%s AND password_hash=%s AND active""",
                (digest(token), account["actor_id"], account["password_hash"]),
            )
            if created.rowcount != 1:
                raise HTTPException(401, "Повторите вход.")
    finally:
        workers.release()
    response.set_cookie(
        COOKIE,
        token,
        max_age=LIFETIME,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https"
        or request.url.hostname not in ("localhost", "127.0.0.1", "testserver"),
        path="/api/v1/office",
    )
    response.set_cookie(
        "shop_staff",
        "1",
        max_age=LIFETIME,
        httponly=True,
        samesite="strict",
        path="/api/v1/consult",
        secure=request.url.scheme == "https",
    )
    return {"ok": True}


@router.post("/logout", summary="Завершить сеанс")
def logout(request: Request, response: Response) -> dict[str, bool]:
    with connect("office") as db:
        db.execute(
            "DELETE FROM shop.sessions WHERE digest=%s", (digest(request.cookies.get(COOKIE, "")),)
        )
    response.delete_cookie(COOKIE, path="/api/v1/office")
    response.delete_cookie("shop_staff", path="/api/v1/consult")
    return {"ok": True}


def identity(db: DB, request: Request) -> DictRow:
    actor = db.execute(
        """SELECT actor_id,email,can_create FROM shop.sessions JOIN shop.accounts USING(actor_id)
    WHERE digest=%s AND expires_at>now() AND active""",
        (digest(request.cookies.get(COOKIE, "")),),
    ).fetchone()
    if actor is None:
        raise HTTPException(401, "Войдите в кабинет.")
    db.execute("SELECT set_config('app.actor',%s,true)", (str(actor["actor_id"]),))
    return actor


def scope(db: DB, sid: UUID) -> None:
    db.execute("SELECT set_config('app.store',%s,true)", (str(sid),))


@contextmanager
def authorized(
    request: Request, sid: UUID, roles: tuple[str, ...] = ("owner",)
) -> Iterator[tuple[DB, DictRow]]:
    with connect("office") as db:
        actor = identity(db, request)
        params = (sid, actor["actor_id"])
        sql = "SELECT permission FROM shop.members WHERE store_id=%s AND actor_id=%s AND enabled"
        if not db.execute(sql, params).fetchone():
            raise HTTPException(404, "Магазин недоступен.")
        scope(db, sid)
        role = db.execute(sql + " FOR SHARE", params).fetchone()
        if not role or role["permission"] not in roles:
            raise HTTPException(403, "Недостаточно прав для этого действия.")
        actor["permission"] = role["permission"]
        yield db, actor


def audit(db: DB, sid: UUID, actor: DictRow, action: str, target: str) -> None:
    db.execute(
        "INSERT INTO shop.audit(store_id,actor_id,action,target) VALUES(%s,%s,%s,%s)",
        (sid, actor["actor_id"], action, target),
    )


@router.get("/me", summary="Мои магазины и роли")
def me(request: Request) -> dict[str, Any]:
    with connect("office") as db:
        actor = identity(db, request)
        memberships = db.execute(
            "SELECT store_id,permission FROM shop.members WHERE actor_id=%s AND enabled ORDER BY store_id",
            (actor["actor_id"],),
        ).fetchall()
        stores = []
        for row in memberships:
            scope(db, row["store_id"])
            profile = db.execute(
                "SELECT COALESCE(name,host) AS name,host,region FROM shop.stores"
            ).fetchone()
            if profile:
                stores.append({**row, **profile})
        return {**actor, "stores": stores}


@router.post("/stores", status_code=201, summary="Открыть магазин")
def create_store(data: NewStore, request: Request) -> dict[str, UUID]:
    sid = uuid4()
    with connect("office") as db:
        actor = identity(db, request)
        if not actor["can_create"]:
            raise HTTPException(403, "Создание магазинов недоступно.")
        scope(db, sid)
        try:
            db.execute(
                "INSERT INTO shop.stores(store_id,name,host,region) VALUES(%s,%s,%s,%s)",
                (sid, data.name, data.host, data.region),
            )
        except psycopg.errors.UniqueViolation as exc:
            raise HTTPException(409, "Этот домен уже занят.") from exc
        db.execute(
            "INSERT INTO shop.members(store_id,actor_id,permission) VALUES(%s,%s,'owner')",
            (sid, actor["actor_id"]),
        )
        audit(db, sid, actor, "Магазин создан", data.host)
    return {"store_id": sid}


@router.patch("/stores/{sid}", summary="Изменить название и регион")
def rename(sid: UUID, data: Profile, request: Request) -> dict[str, bool]:
    with authorized(request, sid) as (db, actor):
        db.execute(
            "UPDATE shop.stores SET name=%s,region=%s WHERE store_id=%s",
            (data.name, data.region, sid),
        )
        audit(db, sid, actor, "Обновлены настройки", data.name)
    return {"ok": True}


@router.get("/stores/{sid}", summary="Открыть доступные разделы магазина")
def overview(sid: UUID, request: Request) -> dict[str, Any]:
    with authorized(request, sid, ALL) as (db, actor):
        role = actor["permission"]
        data: dict[str, Any] = {"permission": role}
        if role == "owner":
            data["members"] = db.execute(
                """SELECT m.actor_id,email,permission FROM shop.members m JOIN shop.accounts USING(actor_id)
            WHERE store_id=%s AND enabled ORDER BY email""",
                (sid,),
            ).fetchall()
            data["audit"] = (
                db.execute("""SELECT email,action,target,created_at FROM shop.audit JOIN shop.accounts USING(actor_id)
            ORDER BY entry DESC LIMIT 20""").fetchall()
            )
        if role in ("owner", "analyst"):
            data["stats"] = {
                r["kind"]: r["amount"]
                for r in db.execute("SELECT kind,count(*) AS amount FROM shop.events GROUP BY kind")
            }
        if role in ("owner", "catalog"):
            data["items"] = db.execute(
                """SELECT i.sku,i.title,o.price_minor,o.stock,o.confirmed_at,o.confirmed_at<now()-interval '15 minutes' AS stale
             FROM shop.items i JOIN shop.offers o ON (i.store_id,i.sku)=(o.store_id,o.sku)
             WHERE i.store_id=%s AND i.version_id=(SELECT live_version FROM shop.stores WHERE store_id=%s)
             ORDER BY i.sku LIMIT 5000""",
                (sid, sid),
            ).fetchall()
        return data


@router.put("/stores/{sid}/members", summary="Назначить или изменить роль сотрудника")
def assign(sid: UUID, data: Membership, request: Request) -> dict[str, bool]:
    with authorized(request, sid) as (db, actor):
        other = db.execute(
            "SELECT actor_id FROM shop.accounts WHERE email=%s AND active", (data.email,)
        ).fetchone()
        if not other:
            raise HTTPException(404, "Сначала создайте учётную запись сотрудника.")
        if other["actor_id"] == actor["actor_id"]:
            raise HTTPException(409, "Нельзя менять собственную роль.")
        db.execute(
            """INSERT INTO shop.members VALUES(%s,%s,%s,true)
        ON CONFLICT(store_id,actor_id) DO UPDATE SET permission=excluded.permission,enabled=true""",
            (sid, other["actor_id"], data.permission),
        )
        title = {"owner": "владелец", "catalog": "редактор каталога", "analyst": "аналитик"}[
            data.permission
        ]
        audit(db, sid, actor, "Назначена роль — " + title, data.email)
    return {"ok": True}


@router.delete("/stores/{sid}/members/{member}", summary="Отозвать доступ")
def remove(sid: UUID, member: UUID, request: Request) -> dict[str, bool]:
    with authorized(request, sid) as (db, actor):
        if member == actor["actor_id"]:
            raise HTTPException(409, "Нельзя отключить собственный доступ.")
        if not db.execute(
            "UPDATE shop.members SET enabled=false WHERE store_id=%s AND actor_id=%s AND enabled",
            (sid, member),
        ).rowcount:
            raise HTTPException(404, "Сотрудник не найден.")
        audit(db, sid, actor, "Доступ отозван", str(member))
    return {"ok": True}


@router.put("/stores/{sid}/offers/{sku}", summary="Подтвердить цену и остаток")
def offer(sid: UUID, sku: str, data: Offer, request: Request) -> dict[str, bool]:
    with authorized(request, sid, ("owner", "catalog")) as (db, actor):
        row = db.execute("SELECT confirmed_at FROM shop.offers WHERE sku=%s", (sku,)).fetchone()
        if not row:
            raise HTTPException(404, "Предложение не найдено.")
        updated = db.execute(
            """UPDATE shop.offers SET price_minor=%s,stock=%s,confirmed_at=clock_timestamp()
        WHERE sku=%s AND confirmed_at=%s AND confirmed_at<clock_timestamp()""",
            (data.price_minor, data.stock, sku, data.confirmed_at),
        )
        if not updated.rowcount:
            raise HTTPException(409, "Предложение изменилось. Обновите страницу.")

        audit(db, sid, actor, "Подтверждена цена и остаток", sku)
    return {"ok": True}
