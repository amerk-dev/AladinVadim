from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# The .env lives at the repository root; resolve it so `uvicorn` started from
# ./backend also picks it up (real env vars still take precedence — Docker path).
_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Application configuration, populated from environment variables."""

    model_config = SettingsConfigDict(
        env_file=(str(_ROOT_ENV), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Default to a local sqlite file so the backend also runs without Postgres.
    database_url: str = "sqlite:///./aladin.db"

    # News analysis via AITUNNEL (OpenAI-compatible). If the key is empty,
    # a built-in heuristic analyzer is used instead.
    aitunnel_api_key: str = ""
    aitunnel_base_url: str = "https://api.aitunnel.ru/v1"
    aitunnel_model: str = "gemma-4-26b-a4b-it"

    # News sources (free RSS, no key: real headlines with links to the source).
    # Comma-separated keys of news_sources.PROVIDERS, e.g. "bing,google".
    news_providers: str = "bing,google"
    news_max_age_days: int = 90      # hard cutoff: never add news older than this
    news_max_items: int = 30         # cap items analyzed per run
    news_language: str = "ru"        # setlang=/hl= for the news feeds
    news_country: str = "RU"         # cc=/gl= for the news feeds
    news_query_suffix: str = ""      # optional extra terms appended to the name
    # Fallback market topics for region news when none are configured in the DB
    # (managed in Settings -> «Темы новостей»). Combined with the region name.
    region_news_terms: str = "трубы, стройматериалы, строительство, полипропилен, ЖКХ"

    # Article full text. The RSS snippet is often just the headline again, so
    # the body is fetched from the article page before the model sees it.
    news_fulltext: bool = True
    news_fulltext_items: int = 12        # how many top items get a full-text fetch
    news_fulltext_chars: int = 1800      # truncate the extracted text to this
    news_fulltext_timeout: float = 12.0
    news_fetch_concurrency: int = 6      # parallel article/LLM requests

    # Near-duplicate detection: same story republished by several outlets.
    # Jaccard similarity of normalized title tokens above this = one cluster.
    news_dup_threshold: float = 0.6

    # LLM batching. A single oversized batch overflows max_tokens, the JSON is
    # truncated and the whole run silently degrades to the heuristic.
    news_batch_size: int = 6
    news_max_tokens: int = 2000

    # Verdicts below this relevance are stored but never raise a signal.
    news_min_relevance: float = 0.5
    # Do not raise a second signal for the same story within this window.
    news_signal_cooldown_hours: int = 48
    # A news signal is checked against price moves for this many days.
    news_verify_days: int = 7
    # Rolling window of the news-pressure digest.
    news_digest_days: int = 14

    seed_on_start: bool = True
    cors_origins: str = "*"

    # Price-spike detection thresholds (see signal_engine).
    spike_threshold_pct: float = 15.0        # % above baseline to flag a spike
    drop_threshold_pct: float = 15.0         # % below baseline to flag a drop
    baseline_window: int = 10                # how many prior points form the baseline

    # How many links are scraped in parallel during a collection run. Keep it
    # modest so a single run doesn't hammer one storefront.
    collect_concurrency: int = 8

    log_level: str = "INFO"


settings = Settings()
