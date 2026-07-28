"""News analysis for competitors and regions, grounded in real price history.

Pipeline:
  * news_sources   -> fresh, deduplicated stories with real article text.
  * relevance gate -> cheap check that the story is even about this competitor
                      or this regional market, before a single token is spent.
  * price context  -> what the competitor's / the region's prices actually did,
                      so a verdict can be tied to observed movement.
  * analyze (LLM)  -> AITUNNEL (OpenAI-compatible) rates relevance, sentiment,
                      impact, confidence and supply risk in small batches; each
                      batch falls back to the keyword heuristic on its own.
  * signals        -> only for relevant, confident verdicts; bound to the
                      affected region/product, deduplicated per story, and
                      later checked against the prices that followed.
"""

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import models
from ..config import settings
from . import news_sources, signal_engine
from .news_sources import Article

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# Verdict
# --------------------------------------------------------------------------
@dataclass
class Verdict:
    """What the analyzer concluded about one story."""

    sentiment: str = "neutral"       # positive | neutral | negative
    impact: str = "low"              # low | medium | high
    summary: str = ""
    supply_risk: bool = False
    relevance: float = 1.0           # 0..1, below the threshold = no signal
    confidence: float = 0.5          # 0..1, downgrades severity
    horizon: str = ""                # now | weeks | months
    evidence: str = ""               # quote backing the verdict
    regions: list[str] = field(default_factory=list)
    products: list[str] = field(default_factory=list)
    by_llm: bool = False


IMPACT_WEIGHT = {"low": 1.0, "medium": 2.0, "high": 3.0}
_SENTIMENTS = {"positive", "neutral", "negative"}
_IMPACTS = {"low", "medium", "high"}
_HORIZONS = {"now", "weeks", "months"}


def _db_cutoff(**delta) -> datetime:
    """Naive-UTC timestamp for comparing against the DB's own timestamps.

    ``created_at`` is filled by the database (``CURRENT_TIMESTAMP`` / ``now()``
    into a naive column, UTC on both backends). Comparing it against a
    tz-aware value is a string comparison against an offset suffix on SQLite,
    so cutoffs are built naive on purpose.
    """
    return (datetime.now(timezone.utc) - timedelta(**delta)).replace(tzinfo=None)


# --------------------------------------------------------------------------
# Keyword heuristic (fallback when no API key, or a batch fails)
# --------------------------------------------------------------------------
# Weighted stems: "банкротство" is not the same news as "отзыв". The old
# equal-weight version counted matches, so a single passing mention of
# "поставки" outranked an actual plant shutdown.
NEGATIVE_KW = {
    "банкрот": 3, "дефицит": 3, "срыв": 3, "перебо": 3, "остановк": 2, "приостанов": 2,
    "авари": 2, "пожар": 2, "санкц": 2, "штраф": 2, "убыт": 2, "сокращ": 2, "закрыл": 2,
    "простой": 2, "задержк": 2, "подорожа": 2, "нехватк": 2, "иск": 1, "суд": 1,
    "проблем": 1, "отзыв": 1, "снижени": 1,
}
POSITIVE_KW = {
    "новый завод": 3, "запуск": 2, "расшир": 2, "инвест": 2, "открыл": 2, "модерниз": 2,
    "нарастил": 2, "увелич": 1, "рекорд": 1, "контракт": 1, "партнёрств": 1, "партнерств": 1,
}
# Supply risk needs both halves: a subject that can break, and something
# breaking it. "Поставки начались" is not a supply risk; "срыв поставок" is.
SUPPLY_SUBJECT = (
    "поставк", "логист", "склад", "отгрузк", "сырь", "производств", "завод",
    "импорт", "перевозк", "фур", "контейнер",
)
SUPPLY_TROUBLE = (
    "срыв", "перебо", "дефицит", "останов", "приостанов", "задержк", "нехватк",
    "сокращ", "закрыт", "авари", "простой", "запрет", "ограничени", "коллапс",
)


def heuristic(article: Article) -> Verdict:
    text = article.text.lower()
    neg = sum(w for k, w in NEGATIVE_KW.items() if k in text)
    pos = sum(w for k, w in POSITIVE_KW.items() if k in text)
    supply = any(s in text for s in SUPPLY_SUBJECT) and any(t in text for t in SUPPLY_TROUBLE)

    if neg > pos + 1:
        sentiment = "negative"
    elif pos > neg + 1:
        sentiment = "positive"
    else:
        sentiment = "neutral"

    strength = max(neg, pos)
    if supply or strength >= 5:
        impact = "high"
    elif strength >= 2:
        impact = "medium"
    else:
        impact = "low"

    title = article.title
    return Verdict(
        sentiment=sentiment,
        impact=impact,
        summary=title if len(title) <= 180 else title[:177] + "…",
        supply_risk=supply,
        # The heuristic cannot judge relevance and knows it: just above the
        # signal threshold, with low confidence so severity stays warning.
        relevance=0.6,
        confidence=0.35,
        horizon="",
        evidence="",
    )


# --------------------------------------------------------------------------
# Relevance gate — before any tokens are spent
# --------------------------------------------------------------------------
def competitor_terms(competitor: models.Competitor) -> list[str]:
    """Brand spellings that must appear in an article about this competitor."""
    terms = [competitor.name]
    terms += [a.strip() for a in (competitor.news_aliases or "").split(",") if a.strip()]
    return terms


def gate_competitor(articles: list[Article], competitor: models.Competitor) -> list[Article]:
    """Drop stories that never mention the brand.

    Search engines happily answer "Контур" with news about СКБ Контур. Without
    this, every such article is analyzed, stored and can raise a signal.
    """
    terms = competitor_terms(competitor)
    return [a for a in articles if news_sources.mentions(a.text, terms)]


def gate_region(articles: list[Article], region: models.Region, topics: list[str]) -> list[Article]:
    """Keep regional stories that touch at least one tracked market topic."""
    terms = topics + [region.name]
    return [a for a in articles if news_sources.mentions(a.text, terms)]


# --------------------------------------------------------------------------
# Providers (public entry points kept stable for the API layer)
# --------------------------------------------------------------------------
def fetch_news(competitor: models.Competitor) -> list[Article]:
    """Fetch recent stories about the competitor from the active news feeds.

    Relevance is controlled by the competitor's ``news_query`` (a distinctive
    phrase for ambiguous names) and verified afterwards against its aliases.
    """
    base = (getattr(competitor, "news_query", "") or "").strip() or competitor.name
    if settings.news_query_suffix.strip():
        base = f"{base} {settings.news_query_suffix.strip()}"
    return news_sources.search(news_sources.Query(base=base))


def active_topic_terms(db: Session) -> list[str]:
    """Active market topics from the DB, falling back to the configured default."""
    terms = list(
        db.scalars(
            select(models.NewsTopic.term)
            .where(models.NewsTopic.active == True)  # noqa: E712
            .order_by(models.NewsTopic.id)
        )
    )
    if not terms:
        terms = [t.strip() for t in settings.region_news_terms.split(",") if t.strip()]
    return terms


def region_news_query(region: models.Region, terms: list[str]) -> news_sources.Query:
    """The region's market-news query: the region name plus the active topics."""
    return news_sources.Query(base=region.name, terms=tuple(terms))


def fetch_region_news(db: Session, region: models.Region) -> list[Article]:
    """Fetch recent market news for a region using the configured topics."""
    return news_sources.search(region_news_query(region, active_topic_terms(db)))


# --------------------------------------------------------------------------
# Historical price context
# --------------------------------------------------------------------------
def _notable_lines(
    db: Session, links: list[models.ProductLink], label
) -> list[str]:
    """Render the links whose prices actually moved, using `label` per link."""
    history_by_link = signal_engine.recent_prices_bulk(
        db, (l.id for l in links), settings.baseline_window + 1
    )
    lines: list[str] = []
    for link in links:
        pts = history_by_link.get(link.id, [])
        if not pts:
            continue
        name = label(link)
        if name is None:
            continue
        latest = pts[0]
        if not latest.in_stock:
            lines.append(f"{name}: НЕТ В НАЛИЧИИ")
            continue
        trend = signal_engine.trend_pct(pts)
        if trend is not None and abs(trend) >= settings.spike_threshold_pct and latest.price:
            arrow = "рост" if trend > 0 else "падение"
            lines.append(
                f"{name}: {latest.price:.0f}₽, {arrow} {trend:+.0f}% к средней за период"
            )
    return lines[:15]


def _competitor_links(db: Session, competitor: models.Competitor) -> list[models.ProductLink]:
    return list(
        db.scalars(
            select(models.ProductLink)
            .where(
                models.ProductLink.competitor_id == competitor.id,
                models.ProductLink.active == True,  # noqa: E712
            )
            .options(selectinload(models.ProductLink.product), selectinload(models.ProductLink.region))
        )
    )


def _region_links(db: Session, region: models.Region) -> list[models.ProductLink]:
    return list(
        db.scalars(
            select(models.ProductLink)
            .where(
                models.ProductLink.region_id == region.id,
                models.ProductLink.active == True,  # noqa: E712
            )
            .options(
                selectinload(models.ProductLink.product),
                selectinload(models.ProductLink.competitor),
            )
        )
    )


def build_price_context(db: Session, competitor: models.Competitor) -> list[str]:
    """Summarize the competitor's recent price dynamics per product/region.

    Only notable moves (|trend| >= threshold or out-of-stock) are reported,
    so the news model can correlate headlines with real price behaviour.
    """
    links = _competitor_links(db, competitor)
    return _notable_lines(
        db,
        links,
        lambda l: f"{l.product.name} / {l.region.name}" if l.product and l.region else None,
    )


def build_region_price_context(db: Session, region: models.Region) -> list[str]:
    """Summarize notable price moves across all competitors in a single region."""
    links = _region_links(db, region)
    return _notable_lines(
        db,
        links,
        lambda l: f"{l.competitor.name} — {l.product.name}" if l.competitor and l.product else None,
    )


# --------------------------------------------------------------------------
# Prompts
# --------------------------------------------------------------------------
_SYSTEM = (
    "Ты аналитик рынка полипропиленовых труб компании РВК (ТМ «Пластик»). "
    "Ты работаешь строго по данным: не выдумываешь фактов, которых нет в тексте новости, "
    "и отвечаешь только валидным JSON."
)

_FIELDS = (
    "Для КАЖДОЙ новости верни объект с полями:\n"
    "  i — индекс новости из входа;\n"
    "  relevance — 0..1, насколько новость реально относится к делу "
    "(реклама, спорт, тёзки бренда, общие статьи без фактов → 0..0.3);\n"
    "  sentiment — positive|neutral|negative;\n"
    "  impact — low|medium|high, влияние на наш бизнес;\n"
    "  confidence — 0..1, насколько ты уверен в оценке;\n"
    "  horizon — now|weeks|months, когда эффект проявится;\n"
    "  supply_risk — true/false, есть ли риск для поставок/сырья/производства;\n"
    "  summary — одна фраза по-русски: что произошло и что это значит для нас;\n"
    "  evidence — короткая цитата из новости, подтверждающая оценку (пустая строка, если нет);\n"
    "  regions — список названий регионов ИЗ СПИСКА НИЖЕ, которых новость касается (может быть пустым);\n"
    "  products — список названий товаров ИЗ СПИСКА НИЖЕ, которых новость касается (может быть пустым).\n"
    'Ответ — JSON-объект вида {"items": [ ... ]}, без пояснений и без markdown.'
)


def _news_payload(items: list[Article]) -> str:
    return json.dumps(
        [{"i": i, "title": a.title, "text": a.body} for i, a in enumerate(items)],
        ensure_ascii=False,
    )


def _catalog_block(regions: list[str], products: list[str]) -> str:
    return (
        f"Известные регионы: {', '.join(regions) if regions else '—'}\n"
        f"Известные товары: {', '.join(products) if products else '—'}\n"
    )


def competitor_prompt(
    items: list[Article], price_context: list[str], competitor: models.Competitor,
    regions: list[str], products: list[str],
) -> str:
    ctx = "\n".join(f"- {l}" for l in price_context) if price_context else "- заметных изменений цен нет"
    return (
        f"Конкурент: «{competitor.name}».\n"
        "Тебе даны свежие новости о нём и ФАКТИЧЕСКАЯ динамика его цен по регионам.\n\n"
        f"Динамика цен конкурента (наши исторические данные):\n{ctx}\n\n"
        f"{_catalog_block(regions, products)}\n"
        f"Новости:\n{_news_payload(items)}\n\n"
        "Соотнеси каждую новость с динамикой цен. Если новость о проблемах с поставками или "
        "производством и по нашим данным цены растут либо товар пропал — повышай impact и "
        "confidence, и упомяни это в summary. Если новость не про этого конкурента — ставь "
        "низкий relevance, а не выдумывай связь.\n\n" + _FIELDS
    )


def region_prompt(
    items: list[Article], price_context: list[str], region_name: str,
    competitors: list[str], products: list[str],
) -> str:
    ctx = "\n".join(f"- {l}" for l in price_context) if price_context else "- заметных изменений цен нет"
    return (
        f"Регион: «{region_name}».\n"
        "Тебе даны свежие РЫНОЧНЫЕ новости по этому региону (строительство, стройматериалы, "
        "ЖКХ, сырьё, логистика) и ФАКТИЧЕСКАЯ динамика цен конкурентов в нём.\n\n"
        f"Динамика цен конкурентов в регионе:\n{ctx}\n\n"
        f"Конкуренты в регионе: {', '.join(competitors) if competitors else '—'}\n"
        f"{_catalog_block([region_name], products)}\n"
        f"Новости:\n{_news_payload(items)}\n\n"
        "Оцени, как каждая новость влияет НА НАС (спрос, цены, поставки, конкуренция) в этом "
        "регионе. sentiment — с точки зрения нашего бизнеса: positive (спрос/возможность для нас), "
        "negative (риск или давление на нас), neutral. Новости про крупные стройки и госпрограммы "
        "обычно positive, про перебои с сырьём и логистикой — negative с высоким impact.\n\n"
        + _FIELDS
    )


# --------------------------------------------------------------------------
# LLM
# --------------------------------------------------------------------------
# Not every model behind AITUNNEL accepts response_format. The first rejection
# switches the process to plain prompting instead of failing every batch.
_json_mode = True


def _chat(prompt: str) -> str:
    """One chat completion. Raises on transport/HTTP errors."""
    global _json_mode

    def _post(with_json_mode: bool) -> httpx.Response:
        body: dict = {
            "model": settings.aitunnel_model,
            "max_tokens": settings.news_max_tokens,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": prompt},
            ],
        }
        if with_json_mode:
            body["response_format"] = {"type": "json_object"}
        return httpx.post(
            f"{settings.aitunnel_base_url.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.aitunnel_api_key}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=90.0,
        )

    resp = _post(_json_mode)
    if _json_mode and resp.status_code in (400, 404, 422):
        logger.info("%s rejected response_format — retrying without it", settings.aitunnel_model)
        _json_mode = False
        resp = _post(False)
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def _extract_rows(text: str) -> list[dict]:
    """Pull the verdict rows out of a model reply that may be wrapped in prose."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?|```$", "", text).strip()

    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start == -1 or end <= start:
            continue
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            continue
        if isinstance(data, list):
            return [r for r in data if isinstance(r, dict)]
        if isinstance(data, dict):
            for key in ("items", "results", "news", "data"):
                value = data.get(key)
                if isinstance(value, list):
                    return [r for r in value if isinstance(r, dict)]
            if "i" in data or "sentiment" in data:
                return [data]
    raise ValueError("no JSON verdicts in the reply")


def _clamp(value, low: float = 0.0, high: float = 1.0, default: float = 0.5) -> float:
    try:
        return max(low, min(high, float(value)))
    except (TypeError, ValueError):
        return default


def _to_verdict(row: dict, article: Article) -> Verdict:
    """Normalize one model row; anything unexpected falls back to a safe value."""
    def _names(key: str) -> list[str]:
        value = row.get(key)
        if isinstance(value, str):
            value = [value]
        return [str(v).strip() for v in value if str(v).strip()] if isinstance(value, list) else []

    sentiment = str(row.get("sentiment", "neutral")).lower()
    impact = str(row.get("impact", "low")).lower()
    horizon = str(row.get("horizon", "")).lower()
    summary = str(row.get("summary") or "").strip() or article.title
    return Verdict(
        sentiment=sentiment if sentiment in _SENTIMENTS else "neutral",
        impact=impact if impact in _IMPACTS else "low",
        summary=summary[:600],
        supply_risk=bool(row.get("supply_risk", False)),
        relevance=_clamp(row.get("relevance", 1.0), default=1.0),
        confidence=_clamp(row.get("confidence", 0.5)),
        horizon=horizon if horizon in _HORIZONS else "",
        evidence=str(row.get("evidence") or "").strip()[:600],
        regions=_names("regions"),
        products=_names("products"),
        by_llm=True,
    )


def _analyze_batch(items: list[Article], prompt: str) -> list[Verdict]:
    """Analyze one batch, retrying once. Falls back per item, never per run."""
    for attempt in (1, 2):
        try:
            rows = _extract_rows(_chat(prompt))
            break
        except Exception as exc:  # noqa: BLE001 - transport, HTTP, JSON, all recoverable
            logger.warning("news batch attempt %d/2 failed: %s", attempt, exc)
    else:
        logger.warning("news batch of %d fell back to the heuristic", len(items))
        return [heuristic(a) for a in items]

    out: list[Verdict | None] = [None] * len(items)
    for position, row in enumerate(rows):
        try:
            idx = int(row.get("i", position))
        except (TypeError, ValueError):
            idx = position
        if 0 <= idx < len(items) and out[idx] is None:
            out[idx] = _to_verdict(row, items[idx])

    missing = [i for i, v in enumerate(out) if v is None]
    for i in missing:
        out[i] = heuristic(items[i])
    if missing:
        logger.warning("model skipped %d/%d items in a batch", len(missing), len(items))
    return out  # type: ignore[return-value]


def analyze(items: list[Article], build_prompt) -> list[Verdict]:
    """Analyze all items in small parallel batches.

    One 30-item request overflows ``max_tokens``, the JSON comes back truncated
    and every verdict in the run is lost. Small batches bound that damage to a
    few items, and running them concurrently keeps the wall time down.
    """
    if not items:
        return []
    if not settings.aitunnel_api_key:
        return [heuristic(a) for a in items]

    size = max(1, settings.news_batch_size)
    batches = [items[i : i + size] for i in range(0, len(items), size)]
    workers = max(1, min(settings.news_fetch_concurrency, len(batches)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="news-llm") as pool:
        results = list(pool.map(lambda b: _analyze_batch(b, build_prompt(b)), batches))
    return [verdict for batch in results for verdict in batch]


# --------------------------------------------------------------------------
# Storage helpers
# --------------------------------------------------------------------------
def _stored_recently(db: Session, scope: str, owner_id: int) -> list[models.NewsItem]:
    stmt = select(models.NewsItem).where(
        models.NewsItem.scope == scope,
        models.NewsItem.created_at >= _db_cutoff(days=settings.news_max_age_days),
    )
    if scope == "competitor":
        stmt = stmt.where(models.NewsItem.competitor_id == owner_id)
    else:
        stmt = stmt.where(models.NewsItem.region_id == owner_id)
    return list(db.scalars(stmt))


def drop_known(db: Session, articles: list[Article], scope: str, owner_id: int) -> list[Article]:
    """Remove stories already stored — by URL *and* by near-identical headline.

    Re-running the analysis a day later returns the same events under fresh
    URLs from other outlets; matching on the URL alone would re-analyze and
    re-signal each of them.
    """
    stored = _stored_recently(db, scope, owner_id)
    known_urls = {n.url.split("?")[0].rstrip("/").lower() for n in stored if n.url}
    known_titles = [news_sources.stems(n.title) for n in stored]

    fresh: list[Article] = []
    for article in articles:
        if article.url.split("?")[0].rstrip("/").lower() in known_urls:
            continue
        key = news_sources.stems(article.title)
        if any(
            len(key & other) / len(key | other) >= settings.news_dup_threshold
            for other in known_titles
            if key and other
        ):
            continue
        fresh.append(article)
    return fresh


def _news_item(article: Article, verdict: Verdict, **scope_ids) -> models.NewsItem:
    return models.NewsItem(
        title=article.title[:500],
        url=article.url[:600],
        source=article.source[:160],
        published_at=article.published_at,
        summary=verdict.summary,
        sentiment=verdict.sentiment,
        impact=verdict.impact,
        relevance=round(verdict.relevance, 2),
        confidence=round(verdict.confidence, 2),
        horizon=verdict.horizon,
        evidence=verdict.evidence,
        dup_count=article.dup_count,
        also_sources=", ".join(article.also_sources[:8]),
        **scope_ids,
    )


# --------------------------------------------------------------------------
# Signals
# --------------------------------------------------------------------------
def _dedup_key(title: str) -> str:
    """Stable key for "the same story", regardless of outlet wording."""
    return " ".join(sorted(news_sources.stems(title)))[:200]


def _recent_news_signal_keys(db: Session) -> set[str]:
    signals = db.scalars(
        select(models.Signal).where(
            models.Signal.kind == "news",
            models.Signal.created_at >= _db_cutoff(hours=settings.news_signal_cooldown_hours),
        )
    )
    return {s.meta.get("dedup_key", "") for s in signals if isinstance(s.meta, dict)}


def _match_names(names: list[str], catalog: dict[str, int]) -> list[int]:
    """Map model-returned names onto ids, ignoring case and stray whitespace."""
    out = []
    for name in names:
        found = catalog.get(name.strip().lower())
        if found is not None and found not in out:
            out.append(found)
    return out


def _should_signal(verdict: Verdict) -> bool:
    if verdict.relevance < settings.news_min_relevance:
        return False
    return verdict.supply_risk or (verdict.sentiment == "negative" and verdict.impact == "high")


def _severity(verdict: Verdict) -> str:
    if verdict.impact == "high" and verdict.confidence >= 0.6:
        return "critical"
    return "warning"


def _price_snapshot(
    db: Session, links: list[models.ProductLink], region_ids: list[int] | None = None
) -> dict[str, float]:
    """Latest price per link, kept on the signal so it can be checked later."""
    scoped = [l for l in links if not region_ids or l.region_id in region_ids]
    history = signal_engine.recent_prices_bulk(db, (l.id for l in scoped), 1)
    snapshot: dict[str, float] = {}
    for link_id, points in history.items():
        if points and points[0].price:
            snapshot[str(link_id)] = round(points[0].price, 2)
    return snapshot


# --------------------------------------------------------------------------
# Analysis entry points
# --------------------------------------------------------------------------
def _run_stats(
    found: int, gated: int, fresh: int, verdicts: list[Verdict], signals: int, duplicates: int
) -> dict:
    by_llm = sum(1 for v in verdicts if v.by_llm)
    analyzer = settings.aitunnel_model if by_llm else "heuristic"
    if by_llm and by_llm < len(verdicts):
        analyzer = f"{settings.aitunnel_model} + эвристика"
    return {
        "found": found,
        "irrelevant_dropped": found - gated,
        "duplicates_folded": duplicates,
        "analyzed": fresh,
        "by_llm": by_llm,
        "signals_created": signals,
        "analyzer": analyzer if verdicts else "—",
    }


def analyze_competitor_news(db: Session, competitor: models.Competitor) -> dict:
    raw = fetch_news(competitor)
    duplicates = sum(a.dup_count for a in raw)
    relevant = gate_competitor(raw, competitor)
    price_context = build_price_context(db, competitor)

    if not relevant:
        note = (
            "Свежих новостей по конкуренту не найдено."
            if not raw
            else f"Найдено {len(raw)}, но ни одна не упоминает бренд — уточните «Запрос новостей» "
            "или добавьте варианты написания в «Синонимы бренда»."
        )
        return {
            **_run_stats(len(raw), 0, 0, [], 0, duplicates),
            "competitor_id": competitor.id,
            "price_context_points": len(price_context),
            "note": note,
        }

    fresh = drop_known(db, relevant, "competitor", competitor.id)
    links = _competitor_links(db, competitor)
    region_catalog = {l.region.name.lower(): l.region_id for l in links if l.region}
    product_catalog = {l.product.name.lower(): l.product_id for l in links if l.product}

    verdicts = analyze(
        fresh,
        lambda batch: competitor_prompt(
            batch, price_context, competitor,
            sorted({l.region.name for l in links if l.region}),
            sorted({l.product.name for l in links if l.product}),
        ),
    )

    seen_keys = _recent_news_signal_keys(db)
    created = 0
    for article, verdict in zip(fresh, verdicts):
        db.add(_news_item(article, verdict, competitor_id=competitor.id, scope="competitor"))
        if not _should_signal(verdict):
            continue
        key = _dedup_key(article.title)
        if key in seen_keys:
            logger.info("news signal suppressed as duplicate: %s", article.title)
            continue
        seen_keys.add(key)

        region_ids = _match_names(verdict.regions, region_catalog)
        product_ids = _match_names(verdict.products, product_catalog)
        db.add(
            models.Signal(
                competitor_id=competitor.id,
                region_id=region_ids[0] if len(region_ids) == 1 else None,
                product_id=product_ids[0] if len(product_ids) == 1 else None,
                kind="news",
                severity=_severity(verdict),
                title=f"Новостной сигнал: {competitor.name}",
                message=verdict.summary,
                recommendation=(
                    "Возможны проблемы с поставками у конкурента — сверьте с динамикой его цен "
                    "и своими остатками, рассмотрите усиление продаж в затронутых регионах."
                ),
                meta={
                    "url": article.url,
                    "source": article.source,
                    "dedup_key": key,
                    "relevance": round(verdict.relevance, 2),
                    "confidence": round(verdict.confidence, 2),
                    "horizon": verdict.horizon,
                    "evidence": verdict.evidence,
                    "price_context": price_context,
                    "price_snapshot": _price_snapshot(db, links, region_ids),
                },
            )
        )
        created += 1

    db.commit()
    return {
        **_run_stats(len(raw), len(relevant), len(fresh), verdicts, created, duplicates),
        "competitor_id": competitor.id,
        "price_context_points": len(price_context),
        "note": "Новых новостей нет — показаны ранее собранные." if not fresh else None,
    }


def analyze_region_news(db: Session, region: models.Region) -> dict:
    """Gather and analyze regional market news that could affect our business."""
    topics = active_topic_terms(db)
    raw = fetch_region_news(db, region)
    duplicates = sum(a.dup_count for a in raw)
    relevant = gate_region(raw, region, topics)
    price_context = build_region_price_context(db, region)

    if not relevant:
        note = (
            "Свежих рыночных новостей по региону не найдено."
            if not raw
            else f"Найдено {len(raw)}, но ни одна не попадает в темы — проверьте «Темы новостей»."
        )
        return {
            **_run_stats(len(raw), 0, 0, [], 0, duplicates),
            "region_id": region.id,
            "price_context_points": len(price_context),
            "note": note,
        }

    fresh = drop_known(db, relevant, "region", region.id)
    links = _region_links(db, region)
    product_catalog = {l.product.name.lower(): l.product_id for l in links if l.product}

    verdicts = analyze(
        fresh,
        lambda batch: region_prompt(
            batch, price_context, region.name,
            sorted({l.competitor.name for l in links if l.competitor}),
            sorted({l.product.name for l in links if l.product}),
        ),
    )

    seen_keys = _recent_news_signal_keys(db)
    created = 0
    for article, verdict in zip(fresh, verdicts):
        db.add(_news_item(article, verdict, region_id=region.id, scope="region"))
        if not _should_signal(verdict):
            continue
        key = _dedup_key(article.title)
        if key in seen_keys:
            logger.info("region news signal suppressed as duplicate: %s", article.title)
            continue
        seen_keys.add(key)

        product_ids = _match_names(verdict.products, product_catalog)
        db.add(
            models.Signal(
                region_id=region.id,
                product_id=product_ids[0] if len(product_ids) == 1 else None,
                kind="news",
                severity=_severity(verdict),
                title=f"Рыночный сигнал: {region.name}",
                message=verdict.summary,
                recommendation=(
                    "Рыночная новость может повлиять на спрос/поставки в регионе — "
                    "сверьте с динамикой цен конкурентов и своими остатками, при необходимости "
                    "скорректируйте цены и активность продаж."
                ),
                meta={
                    "url": article.url,
                    "source": article.source,
                    "dedup_key": key,
                    "relevance": round(verdict.relevance, 2),
                    "confidence": round(verdict.confidence, 2),
                    "horizon": verdict.horizon,
                    "evidence": verdict.evidence,
                    "price_context": price_context,
                    "price_snapshot": _price_snapshot(db, links),
                },
            )
        )
        created += 1

    db.commit()
    return {
        **_run_stats(len(raw), len(relevant), len(fresh), verdicts, created, duplicates),
        "region_id": region.id,
        "price_context_points": len(price_context),
        "note": "Новых новостей нет — показаны ранее собранные." if not fresh else None,
    }


# --------------------------------------------------------------------------
# Did the news actually mean anything? — verification against later prices
# --------------------------------------------------------------------------
def verify_news_signals(db: Session) -> int:
    """Check open news signals against the prices collected since they fired.

    A news signal claims something is about to happen to supply. Once new
    prices arrive, that claim is testable: the snapshot taken at signal time is
    compared with the current one. Confirmed signals are the ones worth
    trusting next time; the rest are visibly marked as not confirmed instead of
    quietly aging out.

    Called after each collection run. Returns the number of signals resolved.
    """
    open_signals = [
        s
        for s in db.scalars(
            select(models.Signal).where(
                models.Signal.kind == "news",
                models.Signal.created_at >= _db_cutoff(days=settings.news_verify_days * 3),
            )
        )
        if isinstance(s.meta, dict) and s.meta.get("price_snapshot") and not s.meta.get("outcome")
    ]
    if not open_signals:
        return 0

    link_ids = {
        int(link_id)
        for s in open_signals
        for link_id in s.meta["price_snapshot"]
        if str(link_id).isdigit()
    }
    latest = signal_engine.recent_prices_bulk(db, link_ids, 1)
    now = datetime.now(timezone.utc)
    resolved = 0

    for sig in open_signals:
        snapshot: dict = sig.meta["price_snapshot"]
        changes: list[float] = []
        out_of_stock = False
        for raw_id, old_price in snapshot.items():
            points = latest.get(int(raw_id)) if str(raw_id).isdigit() else None
            if not points:
                continue
            point = points[0]
            if not point.in_stock:
                out_of_stock = True
            if point.price and old_price:
                changes.append((point.price - float(old_price)) / float(old_price) * 100.0)

        created = sig.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        age_days = (now - created).days
        if not changes and not out_of_stock:
            if age_days >= settings.news_verify_days:
                sig.meta = {**sig.meta, "outcome": "no_data"}
                resolved += 1
            continue

        move = max(changes) if changes else 0.0
        confirmed = out_of_stock or move >= settings.spike_threshold_pct
        if not confirmed and age_days < settings.news_verify_days:
            continue  # still inside the window — give it more time

        sig.meta = {
            **sig.meta,
            "outcome": "confirmed" if confirmed else "not_confirmed",
            "outcome_change_pct": round(move, 1),
            "outcome_out_of_stock": out_of_stock,
            "outcome_checked_days": age_days,
        }
        resolved += 1

    if resolved:
        db.commit()
        logger.info("verified %d news signals against later prices", resolved)
    return resolved


# --------------------------------------------------------------------------
# Rolling digest — the news background, not one headline
# --------------------------------------------------------------------------
def digest(
    db: Session,
    scope: str,
    competitor_id: int | None = None,
    region_id: int | None = None,
    days: int | None = None,
) -> dict:
    """Aggregate stored verdicts into one 0..100 "news pressure" number.

    A single article says little; a fortnight of negative, high-impact,
    confident coverage is what precedes a supply problem. Recent items weigh
    more than older ones inside the window.
    """
    window = days or settings.news_digest_days
    stmt = select(models.NewsItem).where(
        models.NewsItem.scope == scope,
        models.NewsItem.created_at >= _db_cutoff(days=window),
    )
    if competitor_id is not None:
        stmt = stmt.where(models.NewsItem.competitor_id == competitor_id)
    if region_id is not None:
        stmt = stmt.where(models.NewsItem.region_id == region_id)
    items = list(db.scalars(stmt))

    relevant = [n for n in items if (n.relevance or 0) >= settings.news_min_relevance]
    now = datetime.now(timezone.utc)
    negative_score = positive_score = 0.0
    for n in relevant:
        published = n.published_at or n.created_at
        if published and published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        age_days = (now - published).days if published else window
        recency = max(0.3, 1.0 - age_days / max(window, 1))
        weight = IMPACT_WEIGHT.get(n.impact, 1.0) * max(n.confidence or 0.5, 0.2) * recency
        if n.sentiment == "negative":
            negative_score += weight
        elif n.sentiment == "positive":
            positive_score += weight

    # Saturating scale: a couple of strong negatives ≈ 50, a wall of them → 100.
    pressure = round(100 * negative_score / (negative_score + positive_score + 6.0))
    if pressure < 20:
        verdict = "Фон спокойный"
    elif pressure < 50:
        verdict = "Есть отдельные риски"
    elif pressure < 75:
        verdict = "Фон напряжённый"
    else:
        verdict = "Высокое давление новостей"

    return {
        "scope": scope,
        "days": window,
        "total": len(items),
        "relevant": len(relevant),
        "positive": sum(1 for n in relevant if n.sentiment == "positive"),
        "neutral": sum(1 for n in relevant if n.sentiment == "neutral"),
        "negative": sum(1 for n in relevant if n.sentiment == "negative"),
        "high_impact": sum(1 for n in relevant if n.impact == "high"),
        "supply_signals": sum(1 for n in relevant if n.impact == "high" and n.sentiment == "negative"),
        "pressure": max(0, min(100, pressure)),
        "verdict": verdict,
    }
