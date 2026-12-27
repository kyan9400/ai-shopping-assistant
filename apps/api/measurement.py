"""Измерения витрины. В события и метки не попадают вопросы, тексты и артикулы."""

import json
import secrets
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from time import monotonic
from typing import Any
from uuid import UUID, uuid4, uuid5

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from starlette.concurrency import run_in_threadpool

from apps.api.office import digest, protect
from packages.core.consultant import evidence
from packages.core.runtime import STORE, connect, scope, secret

router = APIRouter()
Data = dict[str, Any]
ROOT = "/api/v1/consult"
BUCKET = "shop_bucket"
TOTAL = Counter("shop_answers", "Ответы помощника", ["mode"])
DELAY = Histogram(
    "shop_answer_seconds", "Время до конца ответа", buckets=(0.1, 0.25, 0.5, 1, 2, 4, 6, 8, 12, 20)
)
FIRST = Histogram("shop_first_seconds", "Время до первой фразы")
CLAIMS = Counter("shop_claims", "Проверка фактов", ["result"])
FUNNEL = Counter("shop_events", "События воронки", ["kind"])
LOST = Counter("shop_measurement_errors", "Ошибки записи измерений")
for mode in ("llm", "catalog", "empty", "unknown", "error", "cancelled"):
    TOTAL.labels(mode)
for stage in ("search", "shown", "click", "cart"):
    FUNNEL.labels(stage)
for outcome in ("supported", "unsupported"):
    CLAIMS.labels(outcome)


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request) -> Response:
    if not secrets.compare_digest(
        request.headers.get("authorization", "").encode(), ("Bearer " + secret("metrics")).encode()
    ):
        raise HTTPException(401, "Требуется ключ мониторинга.")
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


def cohort(value: str) -> str:
    return "ABC"[int(digest("laptop-v1:" + value), 16) % 3]


def excluded(request: Request) -> bool:
    ua = request.headers.get("user-agent", "").lower()
    return (
        "shop_staff" in request.cookies
        or request.headers.get("x-shop-test") == "1"
        or any(w in ua for w in ("bot", "spider", "crawler"))
    )


@router.post(
    ROOT + "/trial", dependencies=[Depends(protect)], summary="Закрепить вариант до первого запроса"
)
def allocate(request: Request, response: Response) -> Data:
    if excluded(request):
        raise HTTPException(
            403, "Тестовые посещения, сотрудники и роботы исключены из эксперимента."
        )
    value = request.cookies.get(BUCKET) or secrets.token_urlsafe(32)
    response.set_cookie(
        BUCKET,
        value,
        max_age=90 * 86400,
        path=ROOT,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return {"cohort": cohort(value)}


@dataclass(frozen=True)
class Visit:
    sid: UUID
    group: str
    visitor: str | None
    store: UUID = STORE


def identify(request: Request) -> Visit | None:
    if excluded(request):
        return None
    trial = request.headers.get("x-shop-experiment") == "1"
    bucket = request.cookies.get(BUCKET)
    if trial and not bucket:
        raise HTTPException(409, "Обновите страницу эксперимента.")
    token = request.cookies.get("shop_trial_visit" if trial else "shop_visit", "")
    try:
        sid = UUID(token)
    except ValueError:
        sid = uuid4()
    return Visit(
        sid,
        cohort(bucket) if trial and bucket else "C",
        digest(bucket) if trial and bucket else None,
    )


def record(visit: Visit | None, kind: str) -> None:
    if not visit:
        return
    try:
        with connect("api") as db:
            scope(db, visit.store)
            if kind == "search":
                db.execute(
                    "INSERT INTO shop.visits(store_id,session_id,visitor,cohort) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    (visit.store, visit.sid, visit.visitor, visit.group),
                )
            # Событие каждого вида записывается один раз за окно сессии.
            row = db.execute(
                """SELECT shop.record_event(%s,session_id,%s,cohort,
                    CASE WHEN %s THEN started ELSE clock_timestamp() END) AS result
                FROM shop.visits WHERE session_id=%s AND visitor IS NOT DISTINCT FROM %s::text AND cohort=%s
                AND started>=now()-interval '30 minutes'""",
                (
                    uuid5(visit.sid, kind),
                    kind,
                    kind == "search",
                    visit.sid,
                    visit.visitor,
                    visit.group,
                ),
            ).fetchone()
        if row and row["result"] == "new":
            FUNNEL.labels(kind).inc()
    except psycopg.Error:
        LOST.inc()


def assess(products: Data, answers: list[Data]) -> int:
    items = products.get("items", [])
    facts = evidence(items, products.get("filters", {}).get("max_price_minor")).values()
    valid = 0
    for a in answers:
        for fact in facts:
            if a.get("text") != fact.text:
                continue
            refs = [
                {
                    "number": n,
                    "sku": items[n - 1]["sku"],
                    "version": items[n - 1]["version"],
                    "confirmed_at": items[n - 1]["confirmed_at"],
                    "fields": list(fact.fields),
                }
                for n in fact.sources
            ]
            if a.get("citations") == refs:
                valid += 1
                break
    return valid


def save_quality(
    mode: str,
    products: Data,
    answers: list[Data],
    elapsed: float,
    first: float | None,
    store: UUID = STORE,
) -> None:
    valid = assess(products, answers)
    TOTAL.labels(mode).inc()
    DELAY.observe(elapsed)
    if first is not None:
        FIRST.observe(first)
    CLAIMS.labels("supported").inc(valid)
    CLAIMS.labels("unsupported").inc(len(answers) - valid)
    try:
        with connect("api") as db:
            scope(db, store)
            db.execute(
                """INSERT INTO shop.quality(store_id,mode,channel,elapsed_ms,first_ms,claims,supported,found)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    store,
                    mode,
                    products.get("channel", "none"),
                    round(elapsed * 1000),
                    round(first * 1000) if first is not None else None,
                    len(answers),
                    valid,
                    bool(products.get("items")),
                ),
            )
    except psycopg.Error:
        LOST.inc()


async def observe(source: AsyncGenerator[str, None], visit: Visit | None) -> AsyncIterator[str]:
    started = monotonic()
    products: Data = {}
    answers: list[Data] = []
    first = None
    mode = "cancelled"
    try:
        if visit:
            await run_in_threadpool(record, visit, "search")
        async with aclosing(source):
            async for chunk in source:
                name, body = chunk.split("\ndata: ", 1)
                data = json.loads(body)
                if name == "event: products":
                    products = data
                    if products["items"] and visit:
                        await run_in_threadpool(record, visit, "shown")
                if name == "event: answer":
                    if first is None:
                        first = monotonic() - started
                    answers.append(data)
                if name in ("event: done", "event: error"):
                    mode = data.get("mode", "error")
                    break
                yield chunk
            else:
                return
    finally:
        if visit and visit.group == "C":
            await run_in_threadpool(
                save_quality, mode, products, answers, monotonic() - started, first, visit.store
            )
    yield chunk


def measured(
    source: AsyncGenerator[str, None], visit: Visit | None, request: Request
) -> StreamingResponse:
    response = StreamingResponse(
        observe(source, visit), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )
    if visit:
        name = "shop_trial_visit" if visit.visitor else "shop_visit"
        if request.cookies.get(name) != str(visit.sid):
            response.set_cookie(
                name,
                str(visit.sid),
                max_age=1800,
                path=ROOT,
                httponly=True,
                samesite="strict",
                secure=request.url.scheme == "https",
            )
        response.headers["X-Shop-Session"] = str(visit.sid)
        response.headers["X-Shop-Cohort"] = visit.group
    return response
