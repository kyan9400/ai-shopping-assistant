"""Создать три учебных файла с единым временем подтверждения."""

import csv
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from openpyxl import Workbook


def create(folder: Path, at: datetime | None = None) -> None:
    folder.mkdir(exist_ok=True, parents=True)
    timestamp = (at or datetime.now(UTC)).isoformat(timespec="seconds")
    rows: list[list[str | int]] = [
        [
            "Артикул",
            "Название",
            "Категория",
            "Цена",
            "Остаток",
            "Ссылка",
            "Обновлено",
            "Память",
            "Вес",
        ],
        ["S01", "Север Про", "Ноутбуки", 114900, 5, "/p/s01", timestamp, 32, 1450],
        ["S02", "Вектор", "Ноутбуки", 120000, 3, "/p/s02", timestamp, 32, 1600],
    ]
    with (folder / "sample.csv").open("w", encoding="utf-8-sig", newline="") as out:
        csv.writer(out, delimiter=";", lineterminator="\n").writerows(rows)
    book = Workbook()
    assert book.active is not None
    for row in rows:
        book.active.append(row)
    book.save(folder / "sample.xlsx")
    book.close()
    root = ET.Element("yml_catalog", date=timestamp)
    shop = ET.SubElement(root, "shop")
    ET.SubElement(ET.SubElement(shop, "categories"), "category", id="1").text = "Ноутбуки"
    offers = ET.SubElement(shop, "offers")
    for sku, title, _, price, stock, url, _, ram, weight in rows[1:]:
        offer = ET.SubElement(offers, "offer", id=str(sku), available="true")
        for field, value in {
            "name": title,
            "url": url,
            "price": price,
            "currencyId": "RUB",
            "categoryId": 1,
            "count": stock,
        }.items():
            ET.SubElement(offer, field).text = str(value)
        for label, number in {"Память": ram, "Вес": weight}.items():
            ET.SubElement(offer, "param", name=label).text = str(number)
    ET.indent(root)
    ET.ElementTree(root).write(folder / "sample.yml", encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    create(Path("samples"))
    print("Учебные файлы созданы в каталоге samples.")
