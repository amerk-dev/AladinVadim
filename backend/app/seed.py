"""Seeds the reference data the app is configured around.

Only real, verifiable facts go in here: the regions we sell in, the rival
brands, our own products with our own prices, and the news topics used to
search regional market news.

Deliberately absent: product links and price points. Those describe what a
competitor actually charges, so they may only come from scraping a real
storefront — see Settings -> «Ссылки на товары».
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models

logger = logging.getLogger(__name__)

REGIONS = [
    ("Москва", "msk"),
    ("Санкт-Петербург", "spb"),
    ("Екатеринбург", "ekb"),
    ("Казань", "kzn"),
    ("Новосибирск", "nsk"),
]

# Competitors are rival polypropylene-pipe brands (our company is РВК, tm of
# «Пластик»). (name, website, news_query, news_aliases) — news_query
# disambiguates common names in the news search, and news_aliases lists the
# spellings an article may use, so found articles can be checked for actually
# mentioning the brand ("Контур" otherwise pulls in СКБ Контур).
# Website left empty where the official URL isn't verified (avoid dead links).
COMPETITORS = [
    ("Valtec", "https://valtec.ru", "Valtec трубы", "Valtec, Валтек"),
    ("PRO AQUA", "", "ПРО АКВА трубы", "PRO AQUA, PROAQUA, Про Аква, ПРОАКВА"),
    ("TEBO", "", "TEBO трубы", "TEBO, Тебо"),
    ("Контур", "", "Контур трубы полипропилен", "Контур"),
]

# Default market topics for regional news (editable in Settings -> «Темы новостей»).
# Region news is searched as: "<Регион> (тема1 OR тема2 OR ...)".
NEWS_TOPICS = [
    "полипропиленовые трубы",
    "стройматериалы",
    "строительство",
    "полипропилен",
    "ЖКХ",
]

# РВК's real polypropylene line (spec + our_price = РВК retail price per 2 m
# segment, source: vseinstrumenti.ru РВК catalog). Competitors are compared
# against these equivalent specifications.
PRODUCTS = [
    ("Труба PP-R PN10 SDR11 ⌀20 мм (ХВС)", "PPR-PN10-20", "Полипропилен ХВС", 97.0),
    ("Труба PP-R PN10 SDR11 ⌀25 мм (ХВС)", "PPR-PN10-25", "Полипропилен ХВС", 141.0),
    ("Труба PP-R PN10 SDR11 ⌀32 мм (ХВС)", "PPR-PN10-32", "Полипропилен ХВС", 240.0),
    ("Труба PP-R PN20 SDR6 ⌀20 мм (универсальная)", "PPR-PN20-20", "Полипропилен PN20", 124.0),
    ("Труба PP-R армир. стекловолокном PN20 ⌀32 мм", "PPR-GF-32", "Армированная стекловолокном", 362.0),
    ("Труба PP-R армир. алюминием PN25 ⌀25 мм (отопление)", "PPR-AL-25", "Армированная алюминием", 285.0),
]


def backfill_news_aliases(db: Session) -> int:
    """Fill in brand spellings for seeded competitors that predate the column.

    `seed_if_empty` only runs on a fresh database, so an existing install would
    otherwise keep an empty alias list — and the relevance gate would fall back
    to matching the bare name.  Only empty values are touched, never anything
    the user has typed.
    """
    filled = 0
    for name, _, _, aliases in COMPETITORS:
        competitor = db.scalar(select(models.Competitor).where(models.Competitor.name == name))
        if competitor and not (competitor.news_aliases or "").strip():
            competitor.news_aliases = aliases
            filled += 1
    if filled:
        db.commit()
        logger.info("filled news aliases for %d seeded competitors", filled)
    return filled


def seed_if_empty(db: Session) -> None:
    if db.scalar(select(models.Competitor).limit(1)):
        return

    db.add_all(
        [models.Region(name=n, code=c) for n, c in REGIONS]
        + [
            models.Competitor(name=n, website=w, news_query=q, news_aliases=a)
            for n, w, q, a in COMPETITORS
        ]
        + [models.Product(name=n, sku=s, category=cat, our_price=p) for n, s, cat, p in PRODUCTS]
        + [models.NewsTopic(term=t, active=True) for t in NEWS_TOPICS]
    )
    db.commit()

    logger.info(
        "seeded reference data: %d regions, %d competitors, %d products, %d news topics. "
        "Add product links in Settings to start collecting real prices.",
        len(REGIONS),
        len(COMPETITORS),
        len(PRODUCTS),
        len(NEWS_TOPICS),
    )
