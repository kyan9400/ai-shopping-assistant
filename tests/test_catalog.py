"""Проверки контрактов файлов и правил каталога."""

from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook

from packages.core.catalog import InvalidFile, Report, parse
from scripts.catalog_samples import create

header = "sku;title;category;price;stock;url;updated_at"
item = "01;Модель;Ноутбуки;123,45;0;/p/01;2025-01-01T10:00:00+03:00"


def csv_report(text: str, mapping: dict[str, str] | None = None) -> Report:
    return parse(text.encode(), "csv", "demo.example", mapping or {}, datetime.now(UTC))


@pytest.mark.parametrize("fmt", ["csv", "xlsx", "yml"])
def test_samples(tmp_path: Path, fmt: str) -> None:
    create(tmp_path)
    r = parse(
        (tmp_path / ("sample." + fmt)).read_bytes(), fmt, "demo.example", {}, datetime.now(UTC)
    )
    assert not r.errors and len(r.accepted) == 2
    assert r.accepted[0]["price_minor"] == 11490000


@pytest.mark.parametrize(
    ("old", "bad"),
    [
        ("123,45", "0"),
        ("123,45", "123.345"),
        ("123,45", "NaN"),
        (";0;", ";-1;"),
        ("/p/01", "https://other.example/x"),
        ("2025", "3025"),
        ("+03:00", ""),
        ("Модель", "=тест"),
        ("Ноутбуки", "Телевизоры"),
    ],
)
def test_bad_row(old: str, bad: str) -> None:
    r = csv_report(header + "\n" + item.replace(old, bad))
    assert not r.accepted and r.errors[0]["line"] == 2


def test_mapping() -> None:
    r = csv_report(header.replace("sku", "Код") + "\n" + item, {"sku": "Код"})
    assert r.accepted[0]["price_minor"] == 12345 and r.accepted[0]["sku"] == "01"


def test_duplicates() -> None:
    assert len(csv_report("\n".join([header, item, item])).errors) == 2


def test_untrusted_files() -> None:
    with pytest.raises(InvalidFile):
        parse(b"<!DOCTYPE yml_catalog><yml_catalog/>", "yml", "demo.example", {}, datetime.now(UTC))
    book = Workbook()
    assert book.active
    book.active.append(["=1+1"])
    data = BytesIO()
    book.save(data)
    with pytest.raises(InvalidFile, match="формулы"):
        parse(data.getvalue(), "xlsx", "demo.example", {}, datetime.now(UTC))
