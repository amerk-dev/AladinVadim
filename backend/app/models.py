from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    JSON,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class Region(Base):
    __tablename__ = "regions"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)

    # Matches Competitor/Product: dropping a region drops the links that only
    # exist for it, instead of failing on the FK.
    links: Mapped[list["ProductLink"]] = relationship(
        back_populates="region", cascade="all, delete-orphan"
    )


class Competitor(Base):
    __tablename__ = "competitors"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    website: Mapped[str] = mapped_column(String(400), default="")
    # News search query. Empty -> the competitor name is used.
    news_query: Mapped[str] = mapped_column(String(300), default="")
    # Comma-separated spellings of the brand ("Про Аква, PRO AQUA, ПРОАКВА").
    # An article that mentions none of them is not about this competitor —
    # this is what keeps "Контур" from pulling in news about СКБ Контур.
    news_aliases: Mapped[str] = mapped_column(String(400), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    links: Mapped[list["ProductLink"]] = relationship(
        back_populates="competitor", cascade="all, delete-orphan"
    )


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    sku: Mapped[str] = mapped_column(String(80), default="")
    category: Mapped[str] = mapped_column(String(120), default="")
    our_price: Mapped[float | None] = mapped_column(Float, nullable=True)

    links: Mapped[list["ProductLink"]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )


class ProductLink(Base):
    """A configurable link: competitor's page for a product in a given region.

    This is the core configurable unit. The user adds/edits these in the UI.
    """

    __tablename__ = "product_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    competitor_id: Mapped[int] = mapped_column(ForeignKey("competitors.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"))

    url: Mapped[str] = mapped_column(String(600))
    # Which scraper strategy handles this URL — a key of scrapers.SCRAPERS.
    scraper_type: Mapped[str] = mapped_column(String(40), default="generic")
    # Optional CSS selector override for the generic scraper.
    price_selector: Mapped[str] = mapped_column(String(200), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    competitor: Mapped["Competitor"] = relationship(back_populates="links")
    product: Mapped["Product"] = relationship(back_populates="links")
    region: Mapped["Region"] = relationship(back_populates="links")
    prices: Mapped[list["PricePoint"]] = relationship(
        back_populates="link", cascade="all, delete-orphan"
    )


class PricePoint(Base):
    __tablename__ = "price_points"
    # Every read of this table is "latest N points of one link", so the
    # (link_id, collected_at) pair is what needs covering.
    __table_args__ = (Index("ix_price_points_link_collected", "link_id", "collected_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    link_id: Mapped[int] = mapped_column(ForeignKey("product_links.id"))
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="RUB")
    in_stock: Mapped[bool] = mapped_column(Boolean, default=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str] = mapped_column(Text, default="")

    link: Mapped["ProductLink"] = relationship(back_populates="prices")


class Signal(Base):
    __tablename__ = "signals"
    # The signals list is always "newest first, optionally filtered by kind".
    __table_args__ = (Index("ix_signals_created_at", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    competitor_id: Mapped[int | None] = mapped_column(ForeignKey("competitors.id"), nullable=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id"), nullable=True)

    kind: Mapped[str] = mapped_column(String(40))          # price_spike | price_drop | out_of_stock | news
    severity: Mapped[str] = mapped_column(String(20))      # info | warning | critical
    title: Mapped[str] = mapped_column(String(300))
    message: Mapped[str] = mapped_column(Text, default="")
    recommendation: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class NewsTopic(Base):
    """Editable market topic/keyword used to search regional news.

    Region news queries combine the region name with the active topics, e.g.
    ``Москва (трубы OR стройматериалы OR строительство)``.
    """

    __tablename__ = "news_topics"

    id: Mapped[int] = mapped_column(primary_key=True)
    term: Mapped[str] = mapped_column(String(200), unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class NewsItem(Base):
    __tablename__ = "news_items"
    __table_args__ = (
        # Listing is scoped + newest first; dedupe on repeated analysis runs
        # looks up stored urls by scope owner.
        Index("ix_news_items_competitor", "competitor_id", "created_at"),
        Index("ix_news_items_region_scope", "region_id", "scope"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Either competitor-scoped (competitor_id set) or region-scoped (region_id set).
    competitor_id: Mapped[int | None] = mapped_column(ForeignKey("competitors.id"), nullable=True)
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id"), nullable=True)
    scope: Mapped[str] = mapped_column(String(20), default="competitor")  # competitor | region
    title: Mapped[str] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(600), default="")
    source: Mapped[str] = mapped_column(String(160), default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    sentiment: Mapped[str] = mapped_column(String(20), default="neutral")  # positive|neutral|negative
    impact: Mapped[str] = mapped_column(String(20), default="low")         # low|medium|high
    # How much the article really concerns us (0..1). Low-relevance items stay
    # visible in the list but never raise a signal.
    relevance: Mapped[float] = mapped_column(Float, default=1.0)
    # The analyzer's own certainty (0..1) — downgrades signal severity.
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    horizon: Mapped[str] = mapped_column(String(20), default="")   # now|weeks|months
    # Quote from the article backing the verdict, so a claim can be checked.
    evidence: Mapped[str] = mapped_column(Text, default="")
    # Same story republished elsewhere: how many copies were folded in here.
    dup_count: Mapped[int] = mapped_column(Integer, default=0)
    also_sources: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
