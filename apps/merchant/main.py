"""Учебный сайт продавца с собственной корзиной и журналом обращений."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from packages.core.commerce import ROOT, Data, authentic
from packages.core.runtime import secret

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
cfg = json.loads(secret("demo_shop"))
assets = Path(__file__).parent
api = "http://127.0.0.1:" + str(int(os.getenv("SHOP_PORT", "8094")))
database = "/data/shop.db"
with closing(sqlite3.connect(database)) as db, db:
    db.execute(
        "CREATE TABLE IF NOT EXISTS actions(id TEXT PRIMARY KEY,subject TEXT,kind TEXT,body BLOB)"
    )
    db.execute("CREATE TABLE IF NOT EXISTS visitors(cookie TEXT PRIMARY KEY,subject TEXT)")


def visitor(request: Request) -> str:
    with closing(sqlite3.connect(database)) as db:
        row = db.execute(
            "SELECT subject FROM visitors WHERE cookie=?", (request.cookies.get("shop_visit"),)
        ).fetchone()
        if not row:
            raise HTTPException(401, "Обновите страницу магазина.")
        return str(row[0])


@app.get("/health")
def health() -> Data:
    return {"ok": True}


@app.get("/")
def index(request: Request) -> HTMLResponse:
    html = (
        (assets / "index.html")
        .read_text("utf8")
        .replace("__API__", api)
        .replace("__STORE__", cfg["store"])
    )
    response = HTMLResponse(
        html,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": f"default-src 'self' {api}; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
        },
    )
    try:
        visitor(request)
    except HTTPException:
        cookie = str(uuid4())
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("INSERT INTO visitors VALUES(?,?)", (cookie, str(uuid4())))
        response.set_cookie("shop_visit", cookie, httponly=True, samesite="strict", max_age=86400)
    return response


@app.get("/site/{name}")
def asset(name: str) -> FileResponse:
    if name not in ("demo.js", "demo.css"):
        raise HTTPException(404, "Нет файла.")
    return FileResponse(assets / name)


@app.post("/session")
def session(request: Request) -> JSONResponse:
    if request.headers.get("x-shop-request") != "1":
        raise HTTPException(403, "Нужен запрос витрины.")
    subject = visitor(request)
    try:
        with httpx.Client(timeout=5, trust_env=False) as client:
            response = client.post(
                f"http://api:8000{ROOT}/{cfg['store']}/sessions",
                headers={"Authorization": "Bearer " + cfg["access"]},
                json={"subject": subject},
            )
            response.raise_for_status()
            return JSONResponse(response.json(), headers={"Cache-Control": "no-store"})
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Не удалось подключить магазин.") from exc


@app.get("/summary")
def summary(request: Request) -> JSONResponse:
    subject = visitor(request)
    with closing(sqlite3.connect(database)) as db:
        rows = db.execute(
            "SELECT kind,body FROM actions WHERE subject=? ORDER BY rowid", (subject,)
        ).fetchall()
    result: Data = {"cart": [], "crm": []}
    for kind, body in rows:
        result[kind].append(json.loads(body)["payload"])
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.post("/hooks/{kind}")
async def hook(kind: str, request: Request) -> Data:
    raw = await request.body()
    headers = request.headers
    if not authentic(
        cfg["outbound"], headers.get("x-shop-time", ""), raw, headers.get("x-shop-signature", "")
    ):
        raise HTTPException(401, "Неверная подпись.")
    data = json.loads(raw)
    op = str(UUID(data["id"]))
    if (
        kind not in ("cart", "crm")
        or data["kind"] != kind
        or data["store_id"] != cfg["store"]
        or op != headers.get("idempotency-key")
    ):
        raise HTTPException(409, "Команда не соответствует адресу.")
    if kind == "crm" and data["payload"].get("consent") is not True:
        raise HTTPException(422, "Нет согласия.")
    with closing(sqlite3.connect(database)) as db, db:
        db.execute(
            "INSERT OR IGNORE INTO actions VALUES(?,?,?,?)", (op, data["subject"], kind, raw)
        )
        if db.execute("SELECT body FROM actions WHERE id=?", (op,)).fetchone()[0] != raw:
            raise HTTPException(409, "Команда изменилась.")
    return {"id": op, "status": "accepted", "reference": kind + "-" + op}
