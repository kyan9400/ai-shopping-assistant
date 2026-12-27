"""Витрина магазина. Постоянный ключ применяется только для выпуска сеанса."""

import json
import secrets
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from graphql import (
    FieldNode,
    GraphQLError,
    GraphQLResolveInfo,
    OperationDefinitionNode,
    build_schema,
    execute_sync,
    parse,
    validate,
)
from psycopg.types.json import Jsonb
from pydantic import Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool

from apps.api.consultant import Check, Turn, cache, cards, current, demo, safe_stream, throttle
from apps.api.measurement import Visit, observe, record
from apps.api.office import Form, Offer, digest
from apps.api.ranking import Search, Sku, rank
from packages.core.commerce import ROOT, Connection, Data, authentic, settings

router = APIRouter(prefix=ROOT + "/{sid}", tags=["Интеграции"])


def config(sid: UUID) -> Connection:
    cfg = settings().get(sid)
    if not cfg:
        raise HTTPException(404, "Магазин не подключён.")
    return cfg


async def cors(request: Request, following: Callable[[Request], Awaitable[Response]]) -> Response:
    origin = request.headers.get("origin")
    path = request.url.path
    if not origin or not path.startswith(ROOT + "/"):
        return await following(request)
    parts = path[len(ROOT) + 1 :].split("/")
    try:
        cfg = settings().get(UUID(parts[0]))
    except ValueError:
        cfg = None
    if not cfg or cfg.origin != origin or len(parts) < 2 or parts[1] in ("sessions", "webhooks"):
        return Response("Источник не разрешён.", 403)
    res = Response(status_code=204) if request.method == "OPTIONS" else await following(request)
    res.headers["Access-Control-Allow-Origin"] = origin
    res.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, Idempotency-Key"
    res.headers["Access-Control-Allow-Methods"] = "POST, GET, OPTIONS"
    res.headers.append("Vary", "Origin")
    return res


class Start(Form):
    subject: UUID


class Compare(Form):
    skus: list[Sku] = Field(min_length=2, max_length=4)


class Cart(Check):
    quantity: int = Field(default=1, strict=True, ge=1, le=99)


class Contact(Form):
    consent: Literal[True]
    topic: Literal["selection", "availability", "delivery"]
    sku: Sku | None = None

    @field_validator("consent", mode="before")
    @classmethod
    def explicit(cls, value: object) -> bool:
        if value is not True:
            raise ValueError("Требуется явное согласие")
        return True


class Update(Offer):
    store_id: UUID
    event_id: UUID
    kind: Literal["offer.updated"]
    sku: Sku


class Query(Form):
    query: str = Field(max_length=4000, min_length=1)
    variables: Data = Field(default_factory=dict)
    operationName: str | None = None


def token_key(sid: UUID, token: str) -> str:
    return f"commerce:{sid}:" + digest(token)


def validate_store(sid: UUID, cfg: Connection) -> None:
    with demo(sid) as db:
        if not db.execute("SELECT 1 FROM shop.stores WHERE host=%s", (cfg.host,)).fetchone():
            raise HTTPException(403, "Домен магазина не соответствует настройкам.")


@router.post(
    "/sessions",
    status_code=201,
    summary="Выпустить клиентский токен с привязкой к корзине магазина",
)
def issue(sid: UUID, data: Start, request: Request) -> Data:
    cfg = config(sid)
    if not secrets.compare_digest(
        request.headers.get("authorization", "").encode(), ("Bearer " + cfg.access).encode()
    ):
        raise HTTPException(401, "Нужен серверный ключ магазина.")
    validate_store(sid, cfg)
    token = secrets.token_urlsafe(32)
    with cache() as client:
        client.set(
            token_key(sid, token),
            json.dumps({"subject": str(data.subject), "session": str(uuid4())}),
            ex=1800,
        )
    return {"token": token, "expires_in": 1800}


def session(sid: UUID, request: Request) -> Data:
    auth = request.headers.get("authorization", "")
    key = token_key(sid, auth.removeprefix("Bearer "))
    with cache() as client:
        value = client.get(key) if auth.startswith("Bearer ") else None
    if not value:
        raise HTTPException(401, "Сеанс завершён. Откройте виджет заново.")
    throttle(request, key)
    validate_store(sid, config(sid))
    return {**json.loads(str(value)), "key": key, "store": sid}


Client = Annotated[Data, Depends(session)]
Operation = Annotated[UUID, Header(alias="Idempotency-Key")]


def visit(client: Data) -> Visit:
    return Visit(UUID(client["session"]), "C", None, client["store"])


def show(client: Data, items: list[Data], filters: Data, version: int) -> None:
    state = {
        "subject": client["subject"],
        "session": client["session"],
        "refs": [{"sku": x["sku"], "price_minor": x["price_minor"]} for x in items],
        "version": version,
        "filters": filters,
    }
    with cache() as db:
        if not db.set(client["key"], json.dumps(state), keepttl=True, xx=True):
            raise HTTPException(401, "Сеанс завершён.")


def find(client: Data, data: Search) -> Data:
    record(visit(client), "search")
    result = rank(data, lambda: demo(client["store"]))
    show(client, result["items"], result["filters"], result["version"])
    if result["items"]:
        record(visit(client), "shown")
    return result


def compare_items(client: Data, data: Compare) -> list[Data]:
    if len(set(data.skus)) != len(data.skus):
        raise HTTPException(422, "Укажите разные артикулы.")
    rows = current(data.skus, client["store"])
    if len(rows) != len(data.skus):
        raise HTTPException(409, "Одно из предложений больше недоступно.")
    return rows


@router.post("/search", summary="Поиск по активному каталогу")
def search(data: Search, client: Client) -> Data:
    result = find(client, data)
    return {**result, "items": cards(result["items"])}


@router.post("/compare", summary="Сравнить от двух до четырёх товаров")
def compare(data: Compare, client: Client) -> Data:
    return {"items": cards(compare_items(client, data))}


async def stream(client: Data, text: str) -> AsyncGenerator[str, None]:
    async with aclosing(safe_stream(text, None, client)) as source:
        async for part in source:
            if part.startswith("event: products"):
                result = json.loads(part.split("data: ", 1)[1])
                await run_in_threadpool(
                    show, client, result["items"], result["filters"], result["version"]
                )
            yield part


@router.post(
    "/chat",
    summary="Потоковый подбор с источниками",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
def chat(data: Turn, client: Client) -> StreamingResponse:
    return StreamingResponse(
        observe(stream(client, data.text.strip()), visit(client)),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no"},
    )


def check_item(client: Data, data: Check) -> Data:
    rows = current([data.sku], client["store"])
    if not rows or rows[0]["version"] != data.version or rows[0]["price_minor"] != data.price_minor:
        raise HTTPException(409, "Цена, версия или наличие изменились. Обновите подборку.")
    return rows[0]


@router.post("/check", summary="Проверить цену и ссылку перед открытием")
def check(data: Check, client: Client) -> Data:
    row = check_item(client, data)
    record(visit(client), "click")
    return {**cards([row])[0], "path": row["path"]}


def public(row: Data) -> Data:
    return {k: row[k] for k in ("id", "kind", "state", "attempts", "message", "remote_id")}


def enqueue(client: Data, op: UUID, kind: str, command: Cart | Contact) -> Data:
    sid = client["store"]
    payload = command.model_dump(mode="json")
    with demo(sid) as db:
        existing = db.execute("SELECT * FROM shop.deliveries WHERE id=%s", (op,)).fetchone()
        if not existing:
            if isinstance(command, Cart):
                check_item(client, command)
                if not db.execute(
                    "SELECT 1 FROM shop.offers WHERE sku=%s AND stock>=%s",
                    (command.sku, command.quantity),
                ).fetchone():
                    raise HTTPException(409, "Недостаточный остаток.")
            elif command.sku and not current([command.sku], sid):
                raise HTTPException(409, "Укажите доступный товар.")
            db.execute(
                """INSERT INTO shop.deliveries(store_id,id,subject,session_id,kind,payload)
            VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (sid, op, client["subject"], client["session"], kind, Jsonb(payload)),
            )
            existing = db.execute("SELECT * FROM shop.deliveries WHERE id=%s", (op,)).fetchone()
        if (
            not existing
            or str(existing["subject"]) != client["subject"]
            or existing["kind"] != kind
            or existing["payload"] != payload
        ):
            raise HTTPException(409, "Ключ операции уже использован для другой команды.")
        return public(existing)


@router.post("/cart", status_code=202, summary="Передать товар в корзину магазина")
def cart(data: Cart, client: Client, op: Operation) -> Data:
    return enqueue(client, op, "cart", data)


@router.post("/crm", status_code=202, summary="Создать обращение по явному согласию")
def ticket(data: Contact, client: Client, op: Operation) -> Data:
    return enqueue(client, op, "crm", data)


@router.get("/operations/{op}", summary="Проверить подтверждение магазина")
def operation(op: UUID, client: Client) -> Data:
    with demo(client["store"]) as db:
        row = db.execute(
            "SELECT * FROM shop.deliveries WHERE id=%s AND subject=%s", (op, client["subject"])
        ).fetchone()
        if not row:
            raise HTTPException(404, "Операция недоступна.")
        return public(row)


@router.post("/webhooks/offers", summary="Принять подписанное изменение цены и остатка")
async def incoming(sid: UUID, request: Request) -> Data:
    cfg = config(sid)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 8192:
            raise HTTPException(413, "Превышен размер уведомления.")
        raw.extend(chunk)
    if not authentic(
        cfg.inbound,
        request.headers.get("x-shop-time", ""),
        bytes(raw),
        request.headers.get("x-shop-signature", ""),
    ):
        raise HTTPException(401, "Подпись или время уведомления неверны.")
    try:
        data = Update.model_validate_json(raw)
    except ValidationError as exc:
        raise HTTPException(422, "Проверьте уведомление.") from exc
    if data.store_id != sid or data.confirmed_at > datetime.now(timezone.utc):
        raise HTTPException(422, "Неверный магазин или время подтверждения.")
    return await run_in_threadpool(apply_update, cfg, data)


def apply_update(cfg: Connection, data: Update) -> Data:
    validate_store(data.store_id, cfg)
    with demo(data.store_id) as db:
        if not db.execute("SELECT 1 FROM shop.offers WHERE sku=%s", (data.sku,)).fetchone():
            raise HTTPException(404, "Артикул не найден.")
        result = db.execute(
            "SELECT shop.receive_offer(%s,%s,%s,%s,%s) AS outcome",
            (data.event_id, data.sku, data.price_minor, data.stock, data.confirmed_at),
        ).fetchall()[0]["outcome"]
        if result == "conflict":
            raise HTTPException(409, "Код события занят.")
        return {"result": result}


schema = build_schema(
    (Path(__file__).resolve().parents[2] / "contracts/catalog.graphql").read_text("utf8")
)


def gql_row(x: Data) -> Data:
    return {
        "sku": x["sku"],
        "title": x["title"],
        "priceMinor": str(x["price_minor"]),
        "weightG": x["weight_g"],
        "ramGb": x["ram_gb"],
        "confirmedAt": x["confirmed_at"].isoformat(),
        "version": str(x["version"]),
        "path": x["path"],
    }


def gql_search(info: GraphQLResolveInfo, input: Data) -> list[Data]:
    raw = input.get("maxPriceMinor")
    if raw is not None and (
        not isinstance(raw, str) or not raw.isascii() or not raw.isdigit() or len(raw) > 19
    ):
        raise ValueError("Цена передаётся строкой в копейках.")
    data = Search(
        query=input["query"],
        max_price_minor=int(raw) if raw else None,
        min_ram_gb=input.get("minRamGb"),
        max_weight_g=input.get("maxWeightG"),
    )
    return [gql_row(x) for x in find(info.context, data)["items"]]


def gql_compare(info: GraphQLResolveInfo, skus: list[str]) -> list[Data]:
    return [gql_row(x) for x in compare_items(info.context, Compare(skus=skus))]


@router.post("/graphql", summary="GraphQL каталога · поиск и сравнение")
def graphql(data: Query, client: Client) -> Data:
    try:
        doc = parse(data.query, max_tokens=160)
        operation = doc.definitions[0]
        if (
            len(doc.definitions) != 1
            or not isinstance(operation, OperationDefinitionNode)
            or len(operation.selection_set.selections) != 1
        ):
            raise GraphQLError("Нужна одна операция")
        root = operation.selection_set.selections[0]
        if (
            not isinstance(root, FieldNode)
            or root.name.value not in ("search", "compare")
            or validate(schema, doc, max_errors=3)
        ):
            raise GraphQLError("Неверная выборка")
        result = execute_sync(
            schema,
            doc,
            root_value={"search": gql_search, "compare": gql_compare},
            context_value=client,
            variable_values=data.variables,
            operation_name=data.operationName,
        )
    except (GraphQLError, RecursionError):
        return {
            "data": None,
            "errors": [{"message": "Нужен один запрос search или compare по схеме каталога."}],
        }
    if result.errors:
        cause = result.errors[0].original_error
        return {
            "data": None,
            "errors": [
                {
                    "message": cause.detail
                    if isinstance(cause, HTTPException)
                    else "Не удалось выполнить запрос. Проверьте параметры."
                }
            ],
        }
    return {"data": result.data}
