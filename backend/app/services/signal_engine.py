"""Rule-based signal engine.

Turns a stream of price points into actionable signals. The core heuristic:
a competitor's price that jumps well above its own recent baseline in a
region often means a supply problem (stock shortage, logistics issues) --
an opportunity to win share. A sharp drop may mean a promo/price war.
"""

from collections import defaultdict
from typing import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from .. import models
from ..config import settings


def _baseline(prices: list[float]) -> float | None:
    if not prices:
        return None
    return sum(prices) / len(prices)


def recent_prices(db: Session, link_id: int, limit: int) -> list[models.PricePoint]:
    stmt = (
        select(models.PricePoint)
        .where(models.PricePoint.link_id == link_id, models.PricePoint.ok == True)  # noqa: E712
        .order_by(models.PricePoint.collected_at.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt))


def recent_prices_bulk(
    db: Session, link_ids: Iterable[int], limit: int
) -> dict[int, list[models.PricePoint]]:
    """Latest `limit` price points for many links in a single query.

    The per-link `recent_prices` call is fine in isolation, but the dashboard
    needs history for every link at once — one query each turns into hundreds.
    A window function does the same top-N-per-group server side.

    Returns a dict keyed by link id, each list newest-first; links with no
    points are absent.
    """
    ids = list(link_ids)
    if not ids:
        return {}

    row_number = (
        func.row_number()
        .over(
            partition_by=models.PricePoint.link_id,
            order_by=models.PricePoint.collected_at.desc(),
        )
        .label("rn")
    )
    ranked = (
        select(models.PricePoint, row_number)
        .where(
            models.PricePoint.link_id.in_(ids),
            models.PricePoint.ok == True,  # noqa: E712
        )
        .subquery()
    )
    point_alias = aliased(models.PricePoint, ranked)
    stmt = select(point_alias).where(ranked.c.rn <= limit)

    grouped: dict[int, list[models.PricePoint]] = defaultdict(list)
    for point in db.scalars(stmt):
        grouped[point.link_id].append(point)
    for points in grouped.values():
        points.sort(key=lambda p: p.collected_at, reverse=True)
    return dict(grouped)


def evaluate_link(db: Session, link: models.ProductLink, latest: models.PricePoint) -> list[models.Signal]:
    """Evaluate one link's latest price point and emit signals."""
    signals: list[models.Signal] = []

    # Out of stock is itself a supply signal.
    if not latest.in_stock:
        signals.append(
            models.Signal(
                competitor_id=link.competitor_id,
                product_id=link.product_id,
                region_id=link.region_id,
                kind="out_of_stock",
                severity="warning",
                title="Товара нет в наличии у конкурента",
                message="Позиция отмечена как отсутствующая — возможен перебой с поставками.",
                recommendation="Проверьте свои остатки в этом регионе и рассмотрите активизацию продаж/рекламы.",
                meta={"link_id": link.id},
            )
        )
        return signals

    if latest.price is None:
        return signals

    history = recent_prices(db, link.id, settings.baseline_window + 1)
    # Exclude the latest point from the baseline.
    prior = [p.price for p in history if p.id != latest.id and p.price is not None]
    base = _baseline(prior)
    if base is None or base == 0:
        return signals

    change_pct = (latest.price - base) / base * 100.0

    if change_pct >= settings.spike_threshold_pct:
        signals.append(
            models.Signal(
                competitor_id=link.competitor_id,
                product_id=link.product_id,
                region_id=link.region_id,
                kind="price_spike",
                severity="critical" if change_pct >= settings.spike_threshold_pct * 2 else "warning",
                title=f"Резкий рост цены у конкурента (+{change_pct:.0f}%)",
                message=(
                    f"Цена выросла до {latest.price:.0f} ₽ против среднего {base:.0f} ₽. "
                    "Часто это признак дефицита/проблем с поставками у конкурента."
                ),
                recommendation=(
                    "Удерживайте свою цену и усильте присутствие в этом регионе — "
                    "есть шанс перехватить спрос, пока конкурент дорогой."
                ),
                meta={"link_id": link.id, "baseline": round(base, 2), "change_pct": round(change_pct, 2)},
            )
        )
    elif change_pct <= -settings.drop_threshold_pct:
        signals.append(
            models.Signal(
                competitor_id=link.competitor_id,
                product_id=link.product_id,
                region_id=link.region_id,
                kind="price_drop",
                severity="warning",
                title=f"Конкурент резко снизил цену ({change_pct:.0f}%)",
                message=(
                    f"Цена упала до {latest.price:.0f} ₽ против среднего {base:.0f} ₽ — "
                    "возможна акция или ценовая война."
                ),
                recommendation="Оцените маржу перед реакцией; не обязательно повторять демпинг.",
                meta={"link_id": link.id, "baseline": round(base, 2), "change_pct": round(change_pct, 2)},
            )
        )

    return signals


def trend_pct(history: list[models.PricePoint]) -> float | None:
    """% difference of the latest price vs the baseline of prior points.

    Pure: takes an already-loaded newest-first history so callers that have
    the points in hand don't pay for a second query.
    """
    if len(history) < 2:
        return None
    latest = history[0]
    prior = [p.price for p in history[1:] if p.price is not None]
    base = _baseline(prior)
    if not base or latest.price is None:
        return None
    return round((latest.price - base) / base * 100.0, 2)
