"""Воронка и качество по магазину. Варианты эксперимента сравниваются по посетителям."""

from math import sqrt
from uuid import UUID

from fastapi import APIRouter, Query, Request

from apps.api.measurement import Data
from apps.api.office import authorized

router = APIRouter(tags=["Аналитика"])

# Начало сессии определяется до фильтрации периода. Порядок прихода событий не важен.
FUNNEL = """
WITH starts AS (
 SELECT store_id,session_id,min(occurred_at) AS t
 FROM shop.events WHERE kind='search' AND occurred_at<=now()
 GROUP BY store_id,session_id
 HAVING min(occurred_at)>=now()-make_interval(days=>%s)
), steps AS (
 SELECT s.*,v.visitor,min(e.cohort) AS cohort,count(distinct e.cohort)>1 AS conflict,
 min(e.occurred_at) FILTER(WHERE kind='shown') AS shown,
 bool_or(e.kind='cart') AS cart
 FROM starts s JOIN shop.events e USING(store_id,session_id)
 LEFT JOIN shop.visits v USING(store_id,session_id)
 WHERE e.occurred_at BETWEEN s.t AND least(now(),s.t+interval '30 minutes')
 GROUP BY s.store_id,s.session_id,s.t,v.visitor
), clicks AS (
 SELECT s.*, (SELECT min(e.occurred_at) FROM shop.events e
  WHERE e.store_id=s.store_id AND e.session_id=s.session_id AND e.kind='click'
  AND e.occurred_at BETWEEN s.shown AND least(now(),s.t+interval '30 minutes')) AS clicked
 FROM steps s
), sessions AS (
 SELECT c.*,EXISTS(SELECT 1 FROM shop.events e WHERE e.store_id=c.store_id
  AND e.session_id=c.session_id AND e.kind='cart'
  AND e.occurred_at BETWEEN c.clicked AND least(now(),c.t+interval '30 minutes')) AS through,
 t<=now()-interval '30 minutes' AS mature
 FROM clicks c
)
SELECT visitor,cohort,conflict,count(*) AS searches,count(shown) AS shown,count(clicked) AS clicks,
 count(*) FILTER(WHERE through) AS through,count(*) FILTER(WHERE cart) AS carts,
 count(*) FILTER(WHERE mature) AS mature,count(*) FILTER(WHERE mature AND cart) AS converted
FROM sessions GROUP BY visitor,cohort,conflict
"""
# Нет поиска, либо переход зарегистрирован до первого показа.
GAPS = """
WITH recent AS (
 SELECT DISTINCT store_id,session_id FROM shop.events
 WHERE occurred_at BETWEEN now()-make_interval(days=>%s) AND now()
), timeline AS (
 SELECT session_id,min(occurred_at) FILTER(WHERE kind='search') AS start,
 min(occurred_at) FILTER(WHERE kind='shown') AS shown,
 min(occurred_at) FILTER(WHERE kind='click') AS clicked,
 min(occurred_at) AS earliest
 FROM shop.events JOIN recent USING(store_id,session_id)
 WHERE occurred_at<=now() GROUP BY session_id
)
SELECT count(*) AS missing FROM timeline WHERE start IS NULL OR earliest<start
 OR (clicked<=start+interval '30 minutes' AND (shown IS NULL OR clicked<shown))
"""
QUALITY = """
SELECT count(*) AS turns,count(*) FILTER(WHERE mode='llm') AS llm,
 count(*) FILTER(WHERE mode='catalog') AS fallback,count(*) FILTER(WHERE mode='unknown') AS unknown,
 count(*) FILTER(WHERE mode='empty') AS empty,count(*) FILTER(WHERE mode IN ('error','cancelled')) AS errors,
 count(*) FILTER(WHERE found) AS found,coalesce(sum(claims),0) AS claims,
 coalesce(sum(supported),0) AS supported,
 percentile_disc(0.95) WITHIN GROUP(ORDER BY elapsed_ms) AS p95,
 percentile_disc(0.95) WITHIN GROUP(ORDER BY first_ms) AS first_p95
FROM shop.quality WHERE measured BETWEEN now()-make_interval(days=>%s) AND now()
"""


def totals(rows: list[Data]) -> Data:
    return {
        k: sum(r[k] for r in rows)
        for k in ("searches", "shown", "clicks", "through", "carts", "mature", "converted")
    }


def arm(rows: list[Data]) -> Data:
    sums = totals(rows)
    mature = [r for r in rows if r["mature"]]
    n = len(mature)
    rate = sums["converted"] / sums["mature"] if n else None
    variance = None
    if n >= 2 and rate is not None:
        variance = (
            n
            / (n - 1)
            * sum((r["converted"] - rate * r["mature"]) ** 2 for r in mature)
            / sums["mature"] ** 2
        )
    return {**sums, "visitors": len(rows), "clusters": n, "rate": rate, "variance": variance}


def report(rows: list[Data]) -> Data:
    valid = [r for r in rows if not r["conflict"]]
    groups = {g: arm([r for r in valid if r["visitor"] and r["cohort"] == g]) for g in "ABC"}
    b, c = groups["B"], groups["C"]
    comparison = None
    if all(g["clusters"] >= 30 and g["variance"] and 0 < g["rate"] < 1 for g in (b, c)):
        delta = c["rate"] - b["rate"]
        margin = 1.96 * sqrt(c["variance"] + b["variance"])
        comparison = {"delta": delta, "low": delta - margin, "high": delta + margin}
    return {
        "funnel": totals(valid),
        "arms": groups,
        "comparison": comparison,
        "conflicts": sum(r["searches"] for r in rows if r["conflict"]),
    }


@router.get(
    "/api/v1/office/stores/{sid}/analytics", summary="Конверсия, эксперимент и проверка ответов"
)
def dashboard(sid: UUID, request: Request, days: int = Query(default=7, ge=1, le=90)) -> Data:
    with authorized(request, sid, ("owner", "analyst")) as (db, _):
        rows = db.execute(FUNNEL, (days,)).fetchall()
        gaps = db.execute(GAPS, (days,)).fetchone()
        quality = db.execute(QUALITY, (days,)).fetchone()
        bench = db.execute(
            """SELECT b.version,b.measured,b.total,b.hits,b.mrr,b.channel FROM shop.benchmarks b
          JOIN shop.stores s ON s.store_id=b.store_id AND s.live_version=b.version
          WHERE measured>=now()-make_interval(days=>%s) ORDER BY measured DESC LIMIT 1""",
            (days,),
        ).fetchone()
    result = report(rows)
    result["missing"] = gaps["missing"] if gaps else 0
    result["incomplete"] = bool(result["missing"] or result["conflicts"])
    if result["incomplete"]:
        result["comparison"] = None
    return {**result, "quality": quality, "benchmark": bench, "days": days}
