from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator

from .scrapers import DEFAULT_SCRAPER, SCRAPERS


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Region ---
class RegionIn(BaseModel):
    name: str
    code: str


class RegionOut(ORM):
    id: int
    name: str
    code: str


# --- Competitor ---
class CompetitorIn(BaseModel):
    name: str
    website: str = ""
    news_query: str = ""
    news_aliases: str = ""
    active: bool = True
    notes: str = ""


class CompetitorOut(ORM):
    id: int
    name: str
    website: str
    news_query: str
    news_aliases: str
    active: bool
    notes: str
    created_at: datetime


# --- Product ---
class ProductIn(BaseModel):
    name: str
    sku: str = ""
    category: str = ""
    our_price: float | None = None


class ProductOut(ORM):
    id: int
    name: str
    sku: str
    category: str
    our_price: float | None


# --- ProductLink ---
class ProductLinkIn(BaseModel):
    competitor_id: int
    product_id: int
    region_id: int
    url: str
    scraper_type: str = DEFAULT_SCRAPER
    price_selector: str = ""
    active: bool = True

    @field_validator("url")
    @classmethod
    def _real_url(cls, v: str) -> str:
        v = v.strip()
        if not v.startswith(("http://", "https://")):
            raise ValueError("url must be a real http(s) product page")
        return v

    @field_validator("scraper_type")
    @classmethod
    def _known_scraper(cls, v: str) -> str:
        # There is no fallback scraper any more, so an unknown name here would
        # only surface later as a failed collection.
        if v not in SCRAPERS:
            raise ValueError(f"unknown scraper type {v!r}; expected one of {sorted(SCRAPERS)}")
        return v


class ProductLinkOut(ORM):
    id: int
    competitor_id: int
    product_id: int
    region_id: int
    url: str
    scraper_type: str
    price_selector: str
    active: bool


# --- PricePoint ---
class PricePointOut(ORM):
    id: int
    link_id: int
    price: float | None
    currency: str
    in_stock: bool
    ok: bool
    error: str
    collected_at: datetime


# --- Signal ---
class SignalOut(ORM):
    id: int
    competitor_id: int | None
    product_id: int | None
    region_id: int | None
    kind: str
    severity: str
    title: str
    message: str
    recommendation: str
    meta: dict
    created_at: datetime


# --- News topics ---
class NewsTopicIn(BaseModel):
    term: str
    active: bool = True


class NewsTopicOut(ORM):
    id: int
    term: str
    active: bool


# --- News ---
class NewsItemOut(ORM):
    id: int
    competitor_id: int | None
    region_id: int | None
    scope: str
    title: str
    url: str
    source: str
    published_at: datetime | None
    summary: str
    sentiment: str
    impact: str
    relevance: float
    confidence: float
    horizon: str
    evidence: str
    dup_count: int
    also_sources: str
    created_at: datetime


class NewsDigest(BaseModel):
    """Rolling news background for one competitor or region."""

    scope: str
    days: int
    total: int
    relevant: int
    positive: int
    neutral: int
    negative: int
    high_impact: int
    supply_signals: int
    # 0..100: how much negative, high-impact, recent news is piling up.
    pressure: int
    verdict: str


# --- Dashboard aggregates ---
class MatrixCell(BaseModel):
    link_id: int | None = None
    price: float | None = None
    currency: str = "RUB"
    in_stock: bool = True
    trend_pct: float | None = None      # % change vs baseline
    spike: bool = False
    collected_at: datetime | None = None


class MatrixRow(BaseModel):
    product_id: int
    product_name: str
    our_price: float | None = None
    # keyed by region code -> competitor name -> cell
    cells: dict[str, dict[str, MatrixCell]]


class Matrix(BaseModel):
    regions: list[RegionOut]
    competitors: list[CompetitorOut]
    rows: list[MatrixRow]
