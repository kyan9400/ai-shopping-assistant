"""Общее подключение локального стенда."""

import json
import math
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import UUID

import psycopg
from psycopg.rows import DictRow, dict_row

STORE = UUID("00000000-0000-4000-8000-000000000001")
MODEL = "all-minilm:latest"
MULTI = "qwen3-embedding:0.6b"
TOPIC = "shopping.funnel.v1"


def secret(name: str) -> str:
    return (Path("/run/secrets") / name).read_text().strip()


def connect(role: str) -> psycopg.Connection[DictRow]:
    return psycopg.connect(
        host="db",
        dbname="shopping",
        user="shop_" + role + "_login",
        password=secret(role),
        connect_timeout=4,
        options="-c statement_timeout=6000 -c idle_in_transaction_session_timeout=30000",
        row_factory=dict_row,
    )


def scope(db: psycopg.Connection[DictRow], store: UUID = STORE) -> None:
    db.execute("SELECT set_config('app.store',%s,true)", (str(store),))


def vector(text: str, model: str, timeout: float = 6) -> list[float]:
    if model == "fixture":
        return [1.0] + [0.0] * 383
    if model not in (MODEL, MULTI):
        raise ValueError("Неизвестная модель")
    req = Request(
        "http://ollama:11434/api/embed",
        data=json.dumps({"model": model, "input": text, "truncate": False}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=timeout) as res:
        values = [float(v) for v in json.load(res)["embeddings"][0]]
    if model == MULTI:
        if len(values) != 1024 or not all(map(math.isfinite, values)):
            raise ValueError("Неверная размерность модели")
        values = values[:384]
        norm = math.hypot(*values)
        if not norm or not math.isfinite(norm):
            raise ValueError("Нулевой вектор")
        values = [x / norm for x in values]
    if len(values) != 384 or not all(map(math.isfinite, values)) or not any(values):
        raise ValueError("Некорректный вектор")
    return values
