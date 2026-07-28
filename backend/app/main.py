import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text

from .api import api_router
from .config import settings
from .database import Base, SessionLocal, engine
from .seed import backfill_news_aliases, seed_if_empty

logging.basicConfig(
    level=settings.log_level.upper(),
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


# Columns added to already-shipped tables. `ALTER TABLE ... ADD COLUMN` with a
# constant default is the one schema change every supported backend accepts, so
# additive migrations are just data here instead of hand-written blocks.
_ADDED_COLUMNS: dict[str, dict[str, str]] = {
    "competitors": {
        "news_query": "VARCHAR(300) DEFAULT ''",
        "news_aliases": "VARCHAR(400) DEFAULT ''",
    },
    "news_items": {
        "relevance": "FLOAT DEFAULT 1.0",
        "confidence": "FLOAT DEFAULT 0.5",
        "horizon": "VARCHAR(20) DEFAULT ''",
        "evidence": "TEXT DEFAULT ''",
        "dup_count": "INTEGER DEFAULT 0",
        "also_sources": "TEXT DEFAULT ''",
    },
}


# The full current shape of news_items, as SQLite DDL: column -> (type+default,
# expression to use when the old table doesn't have that column). Only SQLite
# needs it — every other backend got the current shape from create_all.
_NEWS_ITEMS_SQLITE: dict[str, tuple[str, str]] = {
    "id": ("INTEGER PRIMARY KEY", "NULL"),
    "competitor_id": ("INTEGER REFERENCES competitors(id)", "NULL"),
    "region_id": ("INTEGER REFERENCES regions(id)", "NULL"),
    "scope": ("VARCHAR(20) DEFAULT 'competitor'", "'competitor'"),
    "title": ("VARCHAR(500)", "''"),
    "url": ("VARCHAR(600) DEFAULT ''", "''"),
    "source": ("VARCHAR(160) DEFAULT ''", "''"),
    "published_at": ("DATETIME", "NULL"),
    "summary": ("TEXT DEFAULT ''", "''"),
    "sentiment": ("VARCHAR(20) DEFAULT 'neutral'", "'neutral'"),
    "impact": ("VARCHAR(20) DEFAULT 'low'", "'low'"),
    "relevance": ("FLOAT DEFAULT 1.0", "1.0"),
    "confidence": ("FLOAT DEFAULT 0.5", "0.5"),
    "horizon": ("VARCHAR(20) DEFAULT ''", "''"),
    "evidence": ("TEXT DEFAULT ''", "''"),
    "dup_count": ("INTEGER DEFAULT 0", "0"),
    "also_sources": ("TEXT DEFAULT ''", "''"),
    # The default matters: rows inserted without one come back with a NULL
    # timestamp, which fails response validation and hides them from every
    # window query. An earlier rebuild of this table dropped it.
    "created_at": ("DATETIME DEFAULT CURRENT_TIMESTAMP", "CURRENT_TIMESTAMP"),
}


def _rebuild_news_items(old_columns: set[str]) -> None:
    """Recreate news_items in its current shape, carrying existing rows over."""
    columns = ", ".join(f"{name} {ddl}" for name, (ddl, _) in _NEWS_ITEMS_SQLITE.items())
    selected = ", ".join(
        # created_at may exist but be NULL on rows inserted while the default
        # was missing — those are backfilled rather than carried over as NULL.
        f"COALESCE({name}, {fallback})" if name == "created_at" and name in old_columns
        else (name if name in old_columns else fallback)
        for name, (_, fallback) in _NEWS_ITEMS_SQLITE.items()
    )
    names = ", ".join(_NEWS_ITEMS_SQLITE)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE news_items RENAME TO news_items_old"))
        conn.execute(text(f"CREATE TABLE news_items ({columns})"))
        conn.execute(text(f"INSERT INTO news_items ({names}) SELECT {selected} FROM news_items_old"))
        conn.execute(text("DROP TABLE news_items_old"))
    logger.info("rebuilt news_items with the current schema")


def _apply_lightweight_migrations() -> None:
    """Add columns introduced after a DB was first created (SQLite-friendly)."""
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    if "competitors" not in tables:
        return

    # news_items gained region scoping (region_id, scope) and competitor_id became
    # nullable. SQLite can't relax NOT NULL or add a column default in place, so
    # the table is rebuilt whenever either is missing; existing rows are kept
    # (pre-region news is all competitor-scoped).
    if "news_items" in tables and engine.dialect.name == "sqlite":
        news_columns = inspector.get_columns("news_items")
        names = {c["name"] for c in news_columns}
        created_at = next((c for c in news_columns if c["name"] == "created_at"), None)
        stale_shape = "scope" not in names
        no_timestamp_default = created_at is not None and not created_at.get("default")
        if stale_shape or no_timestamp_default:
            _rebuild_news_items(names)

    # Re-inspect: the rebuild above replaced the table, and any remaining
    # additive columns go on top of whichever shape now exists.
    inspector = inspect(engine)
    for table, columns in _ADDED_COLUMNS.items():
        if table not in tables:
            continue
        present = {c["name"] for c in inspector.get_columns(table)}
        missing = {name: ddl for name, ddl in columns.items() if name not in present}
        if not missing:
            continue
        with engine.begin() as conn:
            for name, ddl in missing.items():
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
        logger.info("added columns %s to %s", ", ".join(missing), table)


def _ensure_indexes() -> None:
    """Create indexes added after a table already existed.

    `create_all` emits indexes as part of CREATE TABLE, so a table that is
    already present never picks up a newly declared index — it has to be
    issued separately.
    """
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        present = {ix["name"] for ix in inspector.get_indexes(table.name)}
        for index in table.indexes:
            if index.name not in present:
                index.create(bind=engine, checkfirst=True)
                logger.info("created missing index %s on %s", index.name, table.name)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _apply_lightweight_migrations()
    _ensure_indexes()
    if settings.seed_on_start:
        db = SessionLocal()
        try:
            seed_if_empty(db)
            backfill_news_aliases(db)
        finally:
            db.close()
    yield


app = FastAPI(title="Aladin — Competitor Monitor", version="1.0.0", lifespan=lifespan)

allow_any_origin = settings.cors_origins.strip() == "*"
origins = ["*"] if allow_any_origin else [
    o.strip() for o in settings.cors_origins.split(",") if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    # Browsers reject "Access-Control-Allow-Origin: *" combined with
    # credentials, so only allow them once origins are listed explicitly.
    allow_credentials=not allow_any_origin,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api")


@app.get("/health")
def health():
    return {"status": "ok"}
