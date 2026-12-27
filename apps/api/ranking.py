"""Единая выдача покупателя и проверка качества подбора в кабинете."""

import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from datetime import datetime
from decimal import Decimal
from http.client import HTTPException as TransportError
from threading import BoundedSemaphore
from typing import Annotated, Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from apps.api.office import DB
from packages.core.runtime import MULTI, vector

Sku = Annotated[str, Field(pattern=r"^[A-Za-zА-Яа-яЁё0-9_.-]{1,80}$")]
Measure = Annotated[int, Field(strict=True, ge=1, le=2147483647)]


class Product(BaseModel):
    sku: str
    title: str
    price_minor: int
    weight_g: int | None
    ram_gb: int | None
    version: int
    confirmed_at: datetime
    path: str
    url: str
    available: bool
    score: float
    reasons: list[str]
    exact_match: bool
    lexical: bool
    semantic: bool
    personal: bool


class Selection(BaseModel):
    items: list[Product] = Field(max_length=5)
    mode: Literal["search", "empty"]
    message: str
    channel: Literal["hybrid", "lexical", "fallback"]
    multilingual: bool
    personalized: bool
    version: int
    filters: dict[str, int | str | None]


# Сетевой тайм-аут urllib не ограничивает время разрешения имени контейнера.
pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="vectors")
capacity = BoundedSemaphore(4)


def query_vector(query: str, model: str, deadline: float = 3.5) -> list[float]:
    if not capacity.acquire(blocking=False):
        raise TimeoutError("Кодировщик занят.")
    try:
        job = pool.submit(vector, query, model)
    except RuntimeError as exc:
        capacity.release()
        raise TimeoutError("Кодировщик остановлен.") from exc
    job.add_done_callback(lambda _: capacity.release())
    return job.result(timeout=deadline)


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    max_price_minor: Annotated[int, Field(strict=True, ge=1, le=9223372036854775807)] | None = None
    min_ram_gb: Measure | None = None
    max_weight_g: Measure | None = None
    priority: Literal["balanced", "light", "budget", "memory"] = "balanced"
    favorites: list[Sku] = Field(default_factory=list, max_length=5)
    reference_sku: Sku | None = None


class Search(Preferences):
    query: str = Field(min_length=1, max_length=500)


class Recommendations(Preferences):
    query: str = Field(default="Ноутбук", min_length=1, max_length=500)


# Единицы явно указаны покупателем. Не превращаем субъективные признаки в пороги.
RAM = re.compile(r"(?<![\d.,])(\d{1,5})\s*(?:гб|gb)\b(?!\s*(?:ssd|накопител|диск))")
WEIGHT = re.compile(r"(?<![\d.,])(\d{1,6}(?:[.,]\d{1,3})?)\s*(кг|kg|г|g)\b")
PRICE = re.compile(
    r"(?<!\w)(?:(до|не дороже|бюджет|under|up to|max)\s*)?(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d{1,9})(?:[.,](\d{1,2}))?\s*(тыс(?:яч[аиу]?)?\.?|[kк])?\s*(₽|руб(?:лей|ля)?\.?|rub)?(?![\w])"
)


def interpret(item: Search | Recommendations) -> Search:
    q = item.query.lower().replace("ё", "е")
    values = item.model_dump()

    def tighten(key: str, n: int) -> None:
        if n < 1:
            raise HTTPException(422, "Укажите положительные ограничения.")
        current = values[key]
        values[key] = n if current is None else (max if key == "min_ram_gb" else min)(n, current)

    def memory(m: re.Match[str]) -> str:
        tighten("min_ram_gb", int(m[1]))
        return " "

    def weight(m: re.Match[str]) -> str:
        n = Decimal(m[1].replace(",", "."))
        tighten("max_weight_g", int(n * (1000 if m[2] in ("кг", "kg") else 1)))
        return " "

    def budget(m: re.Match[str]) -> str:
        if not (m[1] or m[4] or m[5]):
            return m[0]
        n = int("".join(m[2].split())) * 100 + int((m[3] or "").ljust(2, "0"))
        if m[1] and not (m[4] or m[5]) and n < 100000:
            raise HTTPException(
                422, "Уточните единицы, например «до 120 тысяч рублей» или «до 1,6 кг»."
            )
        tighten("max_price_minor", n * (1000 if m[4] else 1))
        return " "

    q = WEIGHT.sub(weight, RAM.sub(memory, q))
    q = PRICE.sub(budget, q)
    if values["priority"] == "balanced":
        if re.search(r"\b(легк\w*|полегче|lightweight|lighter)\b", q):
            values["priority"] = "light"
        elif re.search(r"\b(дешев\w*|подешевле|бюджетн\w*|cheap\w*|affordable)\b", q):
            values["priority"] = "budget"
    q = re.sub(r"\b(?:до|от|не тяжелее|минимум|не менее|не более|up to|at least|under)\b", " ", q)
    values["query"] = " ".join(q.strip(" ,.;").split()) or "ноутбук"
    return Search(**values)


def keywords(query: str) -> str:
    words = re.findall(r"[\w-]+", query.lower())
    informative = [
        w
        for w in words
        if w
        not in {"ноутбук", "ноутбуки", "ноутбука", "laptop", "для", "нужен", "ищу", "for", "мне"}
    ]
    terms = " ".join(informative) or query
    aliases = [
        (r"\b(?:программир|разработчи|кодинг)\w*", "разработка программ код"),
        (r"\b(?:учеб|студен|реферат)\w*", "учёба документы"),
        (r"\b(?:поезд|командир|путешеств)\w*", "поездки путешествия"),
        (r"\b(?:видеомонтаж|видеоредакт)\w*", "монтаж видео"),
    ]
    return " ".join([terms] + [a for pattern, a in aliases if re.search(pattern, terms)])


def explain(row: dict[str, Any], args: Search) -> list[str]:
    reasons = []
    if row["exact_match"]:
        reasons.append("Точное совпадение названия или артикула")
    elif row["lexical"]:
        reasons.append("Совпадение по словам или синонимам")
    if row["semantic"]:
        reasons.append("Учтена смысловая близость к запросу")
    if row["personal"]:
        reasons.append("Учтено сходство с выбранными моделями")
    if args.priority == "budget" or args.max_price_minor:
        reasons.append(
            "Цена "
            + format(row["price_minor"] / 100, ",.2f").replace(",", " ").replace(".", ",")
            + " ₽"
        )
    if (args.priority == "light" or args.max_weight_g) and row["weight_g"] is not None:
        reasons.append(f"Вес {row['weight_g']} г")
    if (args.priority == "memory" or args.min_ram_gb) and row["ram_gb"] is not None:
        reasons.append(f"Память {row['ram_gb']} ГБ")
    return reasons or ["В наличии, цена подтверждена"]


LIVE = """SELECT v.encoder,v.version_id,s.host FROM shop.stores s JOIN shop.versions v
ON (s.store_id,s.live_version)=(v.store_id,v.version_id) WHERE v.approved"""


def rank(
    item: Search | Recommendations,
    session: Callable[[], AbstractContextManager[DB]],
    *,
    lexical_only: bool = False,
) -> dict[str, Any]:
    with session() as db:
        live = db.execute(LIVE).fetchone()
        if not live:
            raise HTTPException(409, "Сначала опубликуйте каталог.")
    args = interpret(item)
    model = live["encoder"]
    embedding = None
    channel = "lexical"
    if model != "fixture" and not lexical_only:
        try:
            embedding = json.dumps(query_vector(args.query, model))
            channel = "hybrid"
        except (OSError, TransportError, ValueError, TypeError, KeyError, IndexError):
            channel = "fallback"
    with session() as db:
        if db.execute(LIVE).fetchone() != live:
            raise HTTPException(409, "Каталог обновился. Повторите поиск.")
        refs = [args.reference_sku] if args.reference_sku else args.favorites
        rows = db.execute(
            """SELECT * FROM shop.rank_catalog(%s,%s::vector,%s,%s,%s,%s,%s,%s,%s::text[],%s,%s)""",
            (
                args.query,
                embedding,
                model,
                live["version_id"],
                args.max_price_minor,
                args.min_ram_gb,
                args.max_weight_g,
                args.priority,
                refs,
                args.reference_sku,
                keywords(args.query),
            ),
        ).fetchall()
        if db.execute(LIVE).fetchone() != live:
            raise HTTPException(409, "Каталог обновился. Повторите поиск.")
    for row in rows:
        row["score"] = round(row["score"], 6)
        row["reasons"] = explain(row, args)
        row["available"] = True
        row["url"] = "https://" + live["host"] + row["path"]
    message = "Подборка готова." if rows else "Подходящих предложений нет."
    if channel == "fallback":
        message = "Модель недоступна. Использован поиск по словам и фильтрам. " + message
    return {
        "items": rows,
        "mode": "search" if rows else "empty",
        "message": message,
        "channel": channel,
        "multilingual": model == MULTI and channel == "hybrid",
        "personalized": any(r["personal"] for r in rows),
        "version": live["version_id"],
        "filters": args.model_dump(exclude={"query", "favorites", "reference_sku"}),
    }
