"""Collects prices for configured links and stores signals."""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from ..scrapers import ScrapeResult, get_scraper
from . import news_service, signal_engine

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Job:
    """Everything a scrape needs, detached from the ORM session.

    Worker threads must never touch the Session or lazy-load ORM attributes
    (a Session is not thread-safe), so the fields are copied up front.
    """

    link_id: int
    scraper_type: str
    price_selector: str
    url: str


def _scrape(job: _Job) -> ScrapeResult:
    try:
        scraper = get_scraper(job.scraper_type, job.price_selector)
    except ValueError as exc:
        # Misconfigured link, not a runtime failure — no traceback needed.
        logger.error("link %s: %s", job.link_id, exc)
        return ScrapeResult(ok=False, error=str(exc))

    try:
        return scraper.fetch(job.url)
    except Exception as exc:  # noqa: BLE001 - one bad link must not abort the run
        logger.exception("scraper crashed for link %s (%s)", job.link_id, job.url)
        return ScrapeResult(ok=False, error=f"scraper crashed: {exc}")


def collect_all(db: Session, competitor_id: int | None = None) -> dict:
    """Scrape every active link, then store price points and signals.

    Scraping is network-bound and each link can block for the full scraper
    timeout, so a sequential pass over a few hundred links outlives any
    reasonable request timeout. The fetches run concurrently in a thread pool;
    all database work stays on the calling thread.
    """
    stmt = select(models.ProductLink).where(models.ProductLink.active == True)  # noqa: E712
    if competitor_id is not None:
        stmt = stmt.where(models.ProductLink.competitor_id == competitor_id)

    links = list(db.scalars(stmt))
    if not links:
        return {"links": 0, "collected": 0, "failed": 0}

    jobs = [_Job(l.id, l.scraper_type, l.price_selector, l.url) for l in links]
    workers = max(1, min(settings.collect_concurrency, len(jobs)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="collect") as pool:
        results = list(pool.map(_scrape, jobs))  # map preserves input order

    collected = failed = 0
    for link, result in zip(links, results):
        point = models.PricePoint(
            link_id=link.id,
            price=result.price,
            currency=result.currency,
            in_stock=result.in_stock,
            ok=result.ok,
            error=result.error,
        )
        db.add(point)
        db.flush()  # assign the id, which evaluate_link excludes from its baseline

        if result.ok:
            collected += 1
            for sig in signal_engine.evaluate_link(db, link, point):
                db.add(sig)
        else:
            failed += 1
            logger.warning("link %s (%s) failed: %s", link.id, link.url, result.error)

    db.commit()

    # Fresh prices are exactly what open news signals were waiting for: each
    # one predicted a supply problem and can now be checked against reality.
    verified = news_service.verify_news_signals(db)

    logger.info(
        "collect finished: %d links, %d collected, %d failed, %d news signals verified",
        len(links),
        collected,
        failed,
        verified,
    )
    return {
        "links": len(links),
        "collected": collected,
        "failed": failed,
        "news_signals_verified": verified,
    }
