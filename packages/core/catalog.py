"""Чтение полного каталога ноутбуков. Стоимость в файле указана в рублях."""

import csv
import io
import re
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

from defusedxml.ElementTree import fromstring, iterparse
from openpyxl import load_workbook

LIMIT = 5000
FIELDS = {
    "sku": "Артикул",
    "title": "Название",
    "category": "Категория",
    "price": "Цена",
    "stock": "Остаток",
    "url": "Ссылка",
    "updated_at": "Обновлено",
    "ram_gb": "Память",
    "weight_g": "Вес",
}
REQUIRED = list(FIELDS)[:7]
MAX_FILE = 4 * 1024 * 1024
Row = dict[str, Any]


class InvalidFile(ValueError):
    """Понятная оператору ошибка файла."""


@dataclass
class Report:
    headers: list[str]
    accepted: list[Row]
    errors: list[Row]
    preview: list[Row]


def sheet(data: bytes, fmt: str) -> list[list[str]]:
    if fmt == "csv":
        text = data.decode("utf-8-sig")
        delimiter = ";" if ";" in text.partition("\n")[0] else ","
        result: list[list[str]] = []
        for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True):
            if len(result) > LIMIT or len(row) > 40:
                raise InvalidFile("Превышен предел 5 000 записей или 40 столбцов.")
            result.append(row)
        return result
    if fmt != "xlsx":
        raise InvalidFile("Нужен CSV, XLSX или YML.")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = archive.infolist()
        if (
            len(files) > 120
            or sum(x.file_size for x in files) > 16 * 1024 * 1024
            or any(x.filename.lower().endswith(".bin") or x.flag_bits & 1 for x in files)
        ):
            raise InvalidFile("Книга слишком велика, зашифрована или содержит макросы.")
        for member in files:
            if member.filename.startswith("xl/worksheets/") and member.filename.endswith(".xml"):
                with archive.open(member) as xml:
                    for _, node in iterparse(xml, forbid_dtd=True):
                        if node.tag.endswith("}c"):
                            address = node.get("r", "")
                            if (
                                not re.fullmatch(r"(?:[A-Z]|A[A-N])[1-9][0-9]{0,3}", address)
                                or int(re.sub("[A-Z]", "", address)) > LIMIT + 1
                            ):
                                raise InvalidFile("Превышен предел 5 000 записей или 40 столбцов.")
                        node.clear()
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)
    try:
        if len(book.worksheets) != 1:
            raise InvalidFile("В книге должен быть один лист.")
        result = []
        ws: Any = book.worksheets[0]
        ws.reset_dimensions()
        for cells in ws.iter_rows(max_col=41, max_row=LIMIT + 2):
            if any(cell.data_type in ("f", "e") for cell in cells):
                raise InvalidFile("Замените формулы и ошибки Excel значениями.")
            if cells[40].value is not None:
                raise InvalidFile("Допускается до 40 столбцов.")
            values = ["" if c.value is None else str(c.value) for c in cells[:40]]
            while values and not values[-1]:
                values.pop()
            result.append(values)
        while result and not result[-1]:
            result.pop()
        return result
    finally:
        book.close()


def yml(data: bytes) -> list[Row]:
    root = fromstring(data, forbid_dtd=True)
    if root.tag != "yml_catalog" or root.find("shop/offers") is None:
        raise InvalidFile("Ожидается YML с разделом shop/offers.")
    cats = {node.get("id"): node.text for node in root.findall("shop/categories/category")}
    rows = []
    for node in root.findall("shop/offers/offer"):
        params = {p.get("name"): p.text for p in node.findall("param")}
        rows.append(
            dict(
                sku=node.get("id"),
                title=node.findtext("name"),
                category=cats.get(node.findtext("categoryId")),
                price=node.findtext("price"),
                stock=node.findtext("count"),
                url=node.findtext("url"),
                updated_at=node.findtext("updated_at") or root.get("date"),
                ram_gb=params.get("Память"),
                weight_g=params.get("Вес"),
                currency=node.findtext("currencyId"),
                available=node.get("available", ""),
            )
        )
        if len(rows) > LIMIT:
            raise InvalidFile("Допускается до 5 000 предложений.")
    return rows


def number(value: str, limit: int, zero: bool = False) -> int:
    if not re.fullmatch(r"[0-9]{1,9}", value) or not int(not zero) <= int(value) <= limit:
        raise ValueError
    return int(value)


def validate(raw: Row, host: str, now: datetime) -> Row:
    row = {k: str(v or "").strip() for k, v in raw.items()}
    for key in REQUIRED:
        if not row.get(key):
            raise InvalidFile("Не заполнено поле «" + FIELDS[key] + "».")
    if not re.fullmatch(r"[A-Za-zА-Яа-яЁё0-9_.-]{1,80}", row["sku"]):
        raise InvalidFile("Недопустимый артикул.")
    if len(row["title"]) > 180 or not row["title"].isprintable() or row["title"][0] in "=+@-":
        raise InvalidFile("Проверьте название товара.")
    if row["category"].lower() != "ноутбуки":
        raise InvalidFile("Пилот поддерживает категорию «Ноутбуки».")
    price = row["price"].replace(",", ".")
    if (
        row.get("currency", "RUB") != "RUB"
        or not re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,2})?", price)
        or Decimal(price) <= 0
    ):
        raise InvalidFile("Цена должна быть положительной суммой в рублях с точностью до копейки.")
    try:
        stock = number(row["stock"], 999999, True)
        if row.get("available", "") not in ("", "true" if stock else "false"):
            raise ValueError
    except ValueError as exc:
        raise InvalidFile("Проверьте остаток и признак наличия.") from exc
    try:
        ram = number(row["ram_gb"], 8192) if row.get("ram_gb") else None
        weight = number(row["weight_g"], 100000) if row.get("weight_g") else None
    except ValueError as exc:
        raise InvalidFile("Память и вес укажите целыми положительными числами.") from exc
    url = row["url"]
    try:
        path = urlsplit(url).path
    except ValueError as exc:
        raise InvalidFile("Неверная ссылка.") from exc
    if (
        len(path) > 300
        or not re.fullmatch(r"/[a-zA-Z0-9_-]+(/[a-zA-Z0-9_-]+)*", path)
        or url not in (path, "https://" + host + path)
    ):
        raise InvalidFile("Нужна ссылка на карточку в этом магазине без параметров.")
    try:
        at = datetime.fromisoformat(row["updated_at"])
        if at.tzinfo is None or at > now:
            raise ValueError
    except ValueError as exc:
        raise InvalidFile("Нужна дата с часовым поясом, не позднее текущего момента.") from exc
    return dict(
        sku=row["sku"],
        title=row["title"],
        path=path,
        price_minor=int(Decimal(price) * 100),
        stock=stock,
        confirmed_at=at.astimezone(UTC).isoformat(),
        ram_gb=ram,
        weight_g=weight,
    )


def parse(data: bytes, fmt: str, host: str, mapping: dict[str, str], now: datetime) -> Report:
    if not 0 < len(data) <= MAX_FILE:
        raise InvalidFile("Размер файла должен быть от 1 байта до 4 МБ.")
    try:
        if fmt == "yml":
            headers = []
            rows = yml(data)
        else:
            table = sheet(data, fmt)
            headers = [v.strip() for v in table[0]]
            index = {v.casefold(): i for i, v in enumerate(headers)}
            if len(index) != len(headers) or any(
                not v or not v.isprintable() or len(v) > 96 for v in headers
            ):
                raise InvalidFile("Заголовки должны быть непустыми и уникальными.")
            cols = {}
            for key, alias in FIELDS.items():
                col = (
                    index.get(mapping[key].casefold())
                    if key in mapping
                    else index.get(key, index.get(alias.casefold()))
                )
                if col is not None:
                    cols[key] = col
                elif key in REQUIRED or key in mapping:
                    raise InvalidFile("Укажите столбец для поля «" + alias + "».")
            if len(set(cols.values())) != len(cols):
                raise InvalidFile("Один столбец назначен нескольким полям.")
            rows = [
                {k: line[i] if i < len(line) else "" for k, i in cols.items()}
                if len(line) <= len(headers)
                else {}
                for line in table[1:]
            ]
    except InvalidFile:
        raise
    except Exception as exc:
        raise InvalidFile("Файл не читается. Проверьте формат, кодировку и структуру.") from exc
    if not 1 <= len(rows) <= LIMIT:
        raise InvalidFile("Нужно от 1 до 5 000 строк данных.")
    counts = Counter(str(r.get("sku") or "").strip() for r in rows)
    report = Report(headers, [], [], [])
    for line_no, raw in enumerate(rows, 1 if fmt == "yml" else 2):
        try:
            if not raw:
                raise InvalidFile("В строке больше значений, чем заголовков.")
            item = validate(raw, host, now)
            if counts[item["sku"]] > 1:
                raise InvalidFile("Артикул повторяется в файле.")
            report.accepted.append(item)
            preview = dict(line=line_no, **item)
        except InvalidFile as exc:
            preview = {"line": line_no, "reason": str(exc)}
            report.errors.append(preview)
        if len(report.preview) < 10:
            report.preview.append(preview)
    return report
