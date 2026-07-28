from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..config import settings
from ..database import get_db
from ..scrapers import SCRAPERS
from ..services import news_service, price_service, signal_engine

api_router = APIRouter()


# ======================================================================
# Meta
# ======================================================================
@api_router.get("/meta/scrapers")
def list_scrapers():
    return list(SCRAPERS.keys())


# ======================================================================
# Regions
# ======================================================================
@api_router.get("/regions", response_model=list[schemas.RegionOut])
def list_regions(db: Session = Depends(get_db)):
    return list(db.scalars(select(models.Region).order_by(models.Region.name)))


@api_router.post("/regions", response_model=schemas.RegionOut)
def create_region(data: schemas.RegionIn, db: Session = Depends(get_db)):
    obj = models.Region(**data.model_dump())
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@api_router.delete("/regions/{region_id}")
def delete_region(region_id: int, db: Session = Depends(get_db)):
    obj = db.get(models.Region, region_id)
    if not obj:
        raise HTTPException(404, "region not found")
    db.delete(obj)
    db.commit()
    return {"ok": True}


# ======================================================================
# Competitors
# ======================================================================
@api_router.get("/competitors", response_model=list[schemas.CompetitorOut])
def list_competitors(db: Session = Depends(get_db)):
    return list(db.scalars(select(models.Competitor).order_by(models.Competitor.name)))


@api_router.post("/competitors", response_model=schemas.CompetitorOut)
def create_competitor(data: schemas.CompetitorIn, db: Session = Depends(get_db)):
    obj = models.Competitor(**data.model_dump())
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@api_router.put("/competitors/{competitor_id}", response_model=schemas.CompetitorOut)
def update_competitor(competitor_id: int, data: schemas.CompetitorIn, db: Session = Depends(get_db)):
    obj = db.get(models.Competitor, competitor_id)
    if not obj:
        raise HTTPException(404, "competitor not found")
    for k, v in data.model_dump().items():
        setattr(obj, k, v)
    db.commit()
    db.refresh(obj)
    return obj


@api_router.delete("/competitors/{competitor_id}")
def delete_competitor(competitor_id: int, db: Session = Depends(get_db)):
    obj = db.get(models.Competitor, competitor_id)
    if not obj:
        raise HTTPException(404, "competitor not found")
    db.delete(obj)
    db.commit()
    return {"ok": True}


# ======================================================================
# Products
# ======================================================================
@api_router.get("/products", response_model=list[schemas.ProductOut])
def list_products(db: Session = Depends(get_db)):
    return list(db.scalars(select(models.Product).order_by(models.Product.name)))


@api_router.post("/products", response_model=schemas.ProductOut)
def create_product(data: schemas.ProductIn, db: Session = Depends(get_db)):
    obj = models.Product(**data.model_dump())
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@api_router.put("/products/{product_id}", response_model=schemas.ProductOut)
def update_product(product_id: int, data: schemas.ProductIn, db: Session = Depends(get_db)):
    obj = db.get(models.Product, product_id)
    if not obj:
        raise HTTPException(404, "product not found")
    for k, v in data.model_dump().items():
        setattr(obj, k, v)
    db.commit()
    db.refresh(obj)
    return obj


@api_router.delete("/products/{product_id}")
def delete_product(product_id: int, db: Session = Depends(get_db)):
    obj = db.get(models.Product, product_id)
    if not obj:
        raise HTTPException(404, "product not found")
    db.delete(obj)
    db.commit()
    return {"ok": True}


# ======================================================================
# Product links (the configurable core)
# ======================================================================
@api_router.get("/links", response_model=list[schemas.ProductLinkOut])
def list_links(db: Session = Depends(get_db), competitor_id: int | None = None):
    stmt = select(models.ProductLink)
    if competitor_id is not None:
        stmt = stmt.where(models.ProductLink.competitor_id == competitor_id)
    return list(db.scalars(stmt))


@api_router.post("/links", response_model=schemas.ProductLinkOut)
def create_link(data: schemas.ProductLinkIn, db: Session = Depends(get_db)):
    obj = models.ProductLink(**data.model_dump())
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@api_router.put("/links/{link_id}", response_model=schemas.ProductLinkOut)
def update_link(link_id: int, data: schemas.ProductLinkIn, db: Session = Depends(get_db)):
    obj = db.get(models.ProductLink, link_id)
    if not obj:
        raise HTTPException(404, "link not found")
    for k, v in data.model_dump().items():
        setattr(obj, k, v)
    db.commit()
    db.refresh(obj)
    return obj


@api_router.delete("/links/{link_id}")
def delete_link(link_id: int, db: Session = Depends(get_db)):
    obj = db.get(models.ProductLink, link_id)
    if not obj:
        raise HTTPException(404, "link not found")
    db.delete(obj)
    db.commit()
    return {"ok": True}


# ======================================================================
# Prices / collection
# ======================================================================
@api_router.post("/collect")
def collect(db: Session = Depends(get_db), competitor_id: int | None = None):
    """Run a price-collection cycle over all active links (button-triggered)."""
    return price_service.collect_all(db, competitor_id=competitor_id)


@api_router.get("/links/{link_id}/prices", response_model=list[schemas.PricePointOut])
def link_prices(link_id: int, limit: int = 60, db: Session = Depends(get_db)):
    stmt = (
        select(models.PricePoint)
        .where(models.PricePoint.link_id == link_id)
        .order_by(models.PricePoint.collected_at.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt))


# ======================================================================
# Dashboard matrix
# ======================================================================
@api_router.get("/dashboard/matrix", response_model=schemas.Matrix)
def matrix(db: Session = Depends(get_db)):
    regions = list(db.scalars(select(models.Region).order_by(models.Region.name)))
    competitors = list(db.scalars(select(models.Competitor).order_by(models.Competitor.name)))
    products = list(db.scalars(select(models.Product).order_by(models.Product.name)))
    links = list(db.scalars(select(models.ProductLink)))

    comp_by_id = {c.id: c for c in competitors}
    region_by_id = {r.id: r for r in regions}

    # One query for the whole grid instead of two per cell.
    history_by_link = signal_engine.recent_prices_bulk(
        db, (l.id for l in links), settings.baseline_window + 1
    )
    links_by_product: dict[int, list[models.ProductLink]] = defaultdict(list)
    for link in links:
        links_by_product[link.product_id].append(link)

    rows: list[schemas.MatrixRow] = []
    for product in products:
        cells: dict[str, dict[str, schemas.MatrixCell]] = {r.code: {} for r in regions}
        for link in links_by_product.get(product.id, ()):
            region = region_by_id.get(link.region_id)
            comp = comp_by_id.get(link.competitor_id)
            if not region or not comp:
                continue
            history = history_by_link.get(link.id, [])
            cell = schemas.MatrixCell(link_id=link.id)
            if history:
                p = history[0]
                cell.price = p.price
                cell.currency = p.currency
                cell.in_stock = p.in_stock
                cell.collected_at = p.collected_at
                trend = signal_engine.trend_pct(history)
                cell.trend_pct = trend
                cell.spike = bool(trend is not None and trend >= settings.spike_threshold_pct)
            cells[region.code][comp.name] = cell
        rows.append(
            schemas.MatrixRow(
                product_id=product.id,
                product_name=product.name,
                our_price=product.our_price,
                cells=cells,
            )
        )

    return schemas.Matrix(regions=regions, competitors=competitors, rows=rows)


# ======================================================================
# Signals
# ======================================================================
@api_router.get("/signals", response_model=list[schemas.SignalOut])
def list_signals(db: Session = Depends(get_db), limit: int = 100, kind: str | None = None):
    stmt = select(models.Signal).order_by(models.Signal.created_at.desc()).limit(limit)
    if kind:
        stmt = stmt.where(models.Signal.kind == kind)
    return list(db.scalars(stmt))


@api_router.delete("/signals")
def clear_signals(db: Session = Depends(get_db)):
    db.query(models.Signal).delete()
    db.commit()
    return {"ok": True}


# ======================================================================
# News
# ======================================================================
@api_router.post("/competitors/{competitor_id}/analyze-news")
def analyze_news(competitor_id: int, db: Session = Depends(get_db)):
    comp = db.get(models.Competitor, competitor_id)
    if not comp:
        raise HTTPException(404, "competitor not found")
    return news_service.analyze_competitor_news(db, comp)


@api_router.post("/regions/{region_id}/analyze-news")
def analyze_region_news(region_id: int, db: Session = Depends(get_db)):
    region = db.get(models.Region, region_id)
    if not region:
        raise HTTPException(404, "region not found")
    return news_service.analyze_region_news(db, region)


@api_router.get("/news", response_model=list[schemas.NewsItemOut])
def list_news(
    db: Session = Depends(get_db),
    competitor_id: int | None = None,
    region_id: int | None = None,
    scope: str | None = None,
    min_relevance: float | None = None,
    limit: int = 100,
):
    stmt = select(models.NewsItem).order_by(models.NewsItem.created_at.desc()).limit(limit)
    if competitor_id is not None:
        stmt = stmt.where(models.NewsItem.competitor_id == competitor_id)
    if region_id is not None:
        stmt = stmt.where(models.NewsItem.region_id == region_id)
    if scope is not None:
        stmt = stmt.where(models.NewsItem.scope == scope)
    if min_relevance is not None:
        stmt = stmt.where(models.NewsItem.relevance >= min_relevance)
    return list(db.scalars(stmt))


@api_router.get("/news/digest", response_model=schemas.NewsDigest)
def news_digest(
    db: Session = Depends(get_db),
    scope: str = "competitor",
    competitor_id: int | None = None,
    region_id: int | None = None,
    days: int | None = None,
):
    """Rolling news background: one article is noise, a fortnight is a trend."""
    if scope not in ("competitor", "region"):
        raise HTTPException(400, "scope must be 'competitor' or 'region'")
    return news_service.digest(
        db, scope=scope, competitor_id=competitor_id, region_id=region_id, days=days
    )


# ======================================================================
# News topics (editable market keywords for regional news)
# ======================================================================
@api_router.get("/news-topics", response_model=list[schemas.NewsTopicOut])
def list_news_topics(db: Session = Depends(get_db)):
    return list(db.scalars(select(models.NewsTopic).order_by(models.NewsTopic.id)))


@api_router.post("/news-topics", response_model=schemas.NewsTopicOut)
def create_news_topic(data: schemas.NewsTopicIn, db: Session = Depends(get_db)):
    term = data.term.strip()
    if not term:
        raise HTTPException(400, "term is required")
    existing = db.scalar(select(models.NewsTopic).where(models.NewsTopic.term == term))
    if existing:
        return existing
    obj = models.NewsTopic(term=term, active=data.active)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


@api_router.put("/news-topics/{topic_id}", response_model=schemas.NewsTopicOut)
def update_news_topic(topic_id: int, data: schemas.NewsTopicIn, db: Session = Depends(get_db)):
    obj = db.get(models.NewsTopic, topic_id)
    if not obj:
        raise HTTPException(404, "topic not found")
    obj.term = data.term.strip() or obj.term
    obj.active = data.active
    db.commit()
    db.refresh(obj)
    return obj


@api_router.delete("/news-topics/{topic_id}")
def delete_news_topic(topic_id: int, db: Session = Depends(get_db)):
    obj = db.get(models.NewsTopic, topic_id)
    if not obj:
        raise HTTPException(404, "topic not found")
    db.delete(obj)
    db.commit()
    return {"ok": True}
