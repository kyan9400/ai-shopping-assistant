"""Воронка, стабильность назначения, доверительные интервалы и проверка ссылок."""

import json
from typing import Any

from apps.api.analytics import report
from apps.api.consultant import answer
from apps.api.measurement import assess, cohort
from packages.core.consultant import evidence


def test_claim_audit() -> None:
    rows = [
        dict(
            sku="А01",
            version=1,
            title="Север",
            price_minor=12000000,
            confirmed_at="сейчас",
            ram_gb=32,
            weight_g=1600,
        )
    ]
    products = {"items": rows}
    fact = evidence(rows, None)["Цена1"]
    a = json.loads(answer(fact, rows).split("data: ")[1])
    assert assess(products, [a]) == 1
    assert assess(products, [dict(a, text="Бесплатно"), dict(a, citations=[])]) == 0
    a["citations"][0]["version"] = 2
    assert assess(products, [a]) == 0


def test_groups() -> None:
    values = [cohort(str(i)) for i in range(3000)]
    assert all(850 < values.count(g) < 1150 for g in "ABC")
    assert cohort("пример") == cohort("пример")


def session(
    visitor: str | None, group: str, converted: int, conflict: bool = False
) -> dict[str, Any]:
    return dict(
        visitor=visitor,
        cohort=group,
        searches=1,
        shown=1,
        clicks=1,
        through=converted,
        carts=converted,
        mature=1,
        converted=converted,
        conflict=conflict,
    )


def test_separate_traffic() -> None:
    r = report([session(None, "C", 1), session("а", "C", 0), session("б", "B", 1, True)])
    assert r["funnel"]["searches"] == 2
    assert r["arms"]["C"]["rate"] == 0 and r["arms"]["B"]["rate"] is None
    assert r["conflicts"] == 1 and r["comparison"] is None
    assert report([])["funnel"]["searches"] == 0


def test_clustered_interval() -> None:
    rows = [
        session(str(i) + g, g, int(i < n)) for g, n in (("B", 10), ("C", 20)) for i in range(40)
    ]
    delta = report(rows)["comparison"]
    assert delta["low"] < delta["delta"] == 0.25 < delta["high"]
    # Две сотни поисков одного посетителя не образуют независимую выборку.
    assert (
        report([session("а", "B", 1) | {"mature": 200, "converted": 100}] + rows[40:])["comparison"]
        is None
    )
