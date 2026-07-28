"""Where news comes from, before anything is analyzed.

The stage sequence is deliberate — each step removes work and noise from the
next one:

  providers  -> several free RSS feeds queried in parallel (Strategy + registry,
                same pattern as the price scrapers);
  freshness  -> hard cutoff, undated items dropped;
  clustering -> one story republished by ten outlets becomes one item with
                ``dup_count``, so it is analyzed once and signals once;
  full text  -> the article page is fetched and stripped to its paragraphs,
                because an RSS snippet is usually just the headline again and
                nothing can be judged from it.

Everything here is source-side only: no database, no model calls.
"""

import html as html_lib
import logging
import re
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, quote_plus, urlparse
from xml.etree import ElementTree

import httpx
from bs4 import BeautifulSoup

from ..config import settings

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    ),
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
}
_TAG_RE = re.compile(r"<[^>]+>")
_WORD_RE = re.compile(r"[0-9a-zа-яё]+", re.IGNORECASE)
# Function words carry no topic, and leaving them in makes every pair of
# headlines look 30% similar.
_STOPWORDS = frozenset(
    """
    для что как это над под при без из-за из за над после перед про через
    года году лет млн млрд руб рублей может могут будет были было есть
    свой свои своих него неё них тем том так уже ещё еще все всех весь
    """.split()
)
_MIN_TOKEN = 4
_STEM = 6  # crude Russian stemmer: keep the first 6 chars, drop the inflection
# Providers that need one request per topic shouldn't fan out without bound —
# the topic list is user-editable.
_MAX_VARIANTS = 6


@dataclass(frozen=True)
class Query:
    """What to search for, kept structured until a provider renders it.

    Feeds disagree on syntax: Google News answers ``Екатеринбург (трубы OR
    ЖКХ)`` with a hundred items, Bing News answers the very same string with
    zero. Passing one pre-rendered string to every provider silently loses a
    whole source, so the parts travel separately and each provider spells the
    query the way its own feed expects.
    """

    base: str
    terms: tuple[str, ...] = ()

    def __str__(self) -> str:
        return f"{self.base} ({' OR '.join(self.terms)})" if self.terms else self.base


@dataclass
class Article:
    """One story, already merged across the outlets that republished it."""

    title: str
    url: str
    source: str
    published_at: datetime | None = None
    body: str = ""
    # True once ``body`` holds article text rather than the feed snippet.
    fulltext: bool = False
    dup_count: int = 0
    also_sources: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return f"{self.title} {self.body}"


# --------------------------------------------------------------------------
# Text normalization — shared by dedupe and the relevance gate
# --------------------------------------------------------------------------
def _clean(text: str | None) -> str:
    """Strip markup and decode entities — feeds ship both, models read neither."""
    plain = html_lib.unescape(_TAG_RE.sub(" ", text or ""))
    return re.sub(r"\s+", " ", plain.replace("\xa0", " ")).strip()


def stems(text: str) -> set[str]:
    """Content-word stems of a text, for cheap similarity/matching.

    Russian inflects heavily ("поставки" / "поставок" / "поставкам"), so exact
    token equality would miss most matches; truncating to a common prefix is
    enough for both jobs here and costs nothing.
    """
    out = set()
    for token in _WORD_RE.findall(text.lower().replace("ё", "е")):
        if len(token) < _MIN_TOKEN or token in _STOPWORDS:
            continue
        out.add(token[:_STEM])
    return out


def mentions(text: str, terms: list[str]) -> bool:
    """True if any of the terms (multi-word allowed) appears in the text."""
    haystack = stems(text)
    for term in terms:
        needed = stems(term)
        if needed and needed <= haystack:
            return True
    return False


def _similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# --------------------------------------------------------------------------
# Providers
# --------------------------------------------------------------------------
def _parse_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(item: ElementTree.Element, name: str) -> str:
    """Text of the first child with this local name, namespace-agnostic."""
    for child in item:
        if _local(child.tag) == name:
            return _clean(child.text)
    return ""


# Hosts that only ever hand out a redirect stub instead of the article. Their
# pages carry no text worth fetching, so full-text extraction skips them and
# clustering prefers a direct link to the same story when one exists.
_STUB_HOSTS = ("news.google.com",)


def is_stub(url: str) -> bool:
    return any(host in url for host in _STUB_HOSTS)


class NewsProvider(ABC):
    """A news feed. Concrete providers only build a query URL and read an item."""

    key: str = "base"
    label: str = "News"

    @abstractmethod
    def feed_url(self, query: str) -> str:  # pragma: no cover - interface
        ...

    def normalize_url(self, link: str) -> str:
        """Turn a feed's tracking/redirect link into the article URL."""
        return link

    def normalize_title(self, title: str, source: str) -> str:
        """Strip feed-specific decoration from a headline."""
        return title

    def variants(self, query: Query) -> list[str]:
        """Render a query as the feed strings this provider should request."""
        return [str(query)]

    def fetch(self, query: str) -> list[Article]:
        try:
            resp = httpx.get(
                self.feed_url(query),
                headers=_HEADERS,
                timeout=30.0,
                follow_redirects=True,
            )
            resp.raise_for_status()
            root = ElementTree.fromstring(resp.content)
        except (httpx.HTTPError, ElementTree.ParseError) as exc:
            logger.warning("%s: fetch failed for %r: %s", self.key, query, exc)
            return []

        items: list[Article] = []
        for item in root.findall(".//item"):
            title = _clean(item.findtext("title", ""))
            link = self.normalize_url((item.findtext("link") or "").strip())
            if not title or not link:
                continue
            source = _child_text(item, "Source") or _child_text(item, "source")
            if not source:
                source = urlparse(link).netloc.replace("www.", "") or self.label
            items.append(
                Article(
                    title=self.normalize_title(title, source),
                    url=link,
                    source=source,
                    published_at=_parse_date(item.findtext("pubDate")),
                    body=_clean(item.findtext("description", "")) or title,
                )
            )
        logger.info("%s: %d items for %r", self.key, len(items), query)
        return items


class BingNews(NewsProvider):
    key = "bing"
    label = "Bing Новости"

    def variants(self, query: Query) -> list[str]:
        """One request per topic: Bing News RSS returns nothing for OR-queries."""
        if not query.terms:
            return [query.base]
        return [f"{query.base} {term}" for term in query.terms[:_MAX_VARIANTS]]

    def feed_url(self, query: str) -> str:
        return (
            "https://www.bing.com/news/search?"
            f"q={quote_plus(query)}&format=rss"
            f"&setlang={settings.news_language}&cc={settings.news_country}"
        )

    def normalize_url(self, link: str) -> str:
        """Bing wraps links as .../apiclick.aspx?...&url=<real>."""
        try:
            if "bing.com/news/apiclick" in link:
                real = parse_qs(urlparse(link).query).get("url")
                if real:
                    return real[0]
        except ValueError:
            pass
        return link


class GoogleNews(NewsProvider):
    """Google News RSS — a different index and different outlets than Bing.

    Its links resolve to a JavaScript interstitial that never exposes the
    article URL, so these items contribute discovery and headlines only: no
    full text, and clustering hands the story over to a direct link whenever
    another provider found the same one.
    """

    key = "google"
    label = "Google Новости"

    def feed_url(self, query: str) -> str:
        lang, country = settings.news_language, settings.news_country
        return (
            "https://news.google.com/rss/search?"
            f"q={quote_plus(query)}&hl={lang}&gl={country}&ceid={country}:{lang}"
        )

    def normalize_title(self, title: str, source: str) -> str:
        """Google appends " - <Outlet>" to every headline; the outlet is
        already a separate field, and the suffix skews title similarity."""
        if source and title.endswith(f" - {source}"):
            return title[: -len(source) - 3].strip()
        return title


PROVIDERS: dict[str, NewsProvider] = {p.key: p for p in (BingNews(), GoogleNews())}


def active_providers() -> list[NewsProvider]:
    keys = [k.strip().lower() for k in settings.news_providers.split(",") if k.strip()]
    providers = []
    for key in keys:
        provider = PROVIDERS.get(key)
        if provider is None:
            logger.warning("unknown news provider %r (known: %s)", key, sorted(PROVIDERS))
            continue
        providers.append(provider)
    return providers or [PROVIDERS["bing"]]


# --------------------------------------------------------------------------
# Full text
# --------------------------------------------------------------------------
# Chrome, menus and related-article rails are all made of <p> too — they have
# to go before the paragraphs are collected.
_BOILERPLATE_TAGS = (
    "script", "style", "noscript", "nav", "header", "footer",
    "aside", "form", "figure", "iframe", "svg",
)
_MIN_PARAGRAPH = 40


def extract_article_text(html: bytes | str, limit: int) -> str:
    """Readability-lite: the article's own paragraphs, boilerplate removed."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(_BOILERPLATE_TAGS):
        tag.decompose()

    root = soup.find("article") or soup.body or soup
    paragraphs = [p.get_text(" ", strip=True) for p in root.find_all("p")]
    text = " ".join(p for p in paragraphs if len(p) >= _MIN_PARAGRAPH)

    if len(text) < 200:
        # Paywalled, JS-rendered or exotic markup — the meta description is
        # still better than the feed's one-line snippet.
        meta = soup.find("meta", attrs={"property": "og:description"}) or soup.find(
            "meta", attrs={"name": "description"}
        )
        fallback = _clean(meta.get("content")) if meta and meta.get("content") else ""
        text = max(text, fallback, key=len)

    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit].rsplit(" ", 1)[0] if len(text) > limit else text


def _load_fulltext(article: Article) -> None:
    """Fetch one article page and replace its snippet body with real text."""
    try:
        resp = httpx.get(
            article.url,
            headers=_HEADERS,
            timeout=settings.news_fulltext_timeout,
            follow_redirects=True,
        )
        if resp.status_code >= 400:
            logger.info("full text %s: HTTP %s", article.url, resp.status_code)
            return
        # Redirect chains (Google News, trackers) end at the real article.
        article.url = str(resp.url)
        text = extract_article_text(resp.content[:1_500_000], settings.news_fulltext_chars)
    except (httpx.HTTPError, ValueError) as exc:
        logger.info("full text %s failed: %s", article.url, exc)
        return

    if len(text) > len(article.body):
        article.body = text
        article.fulltext = True


def load_fulltext(articles: list[Article]) -> int:
    """Fetch article bodies for the top items, in parallel. Returns the count."""
    if not settings.news_fulltext:
        return 0
    # Redirect stubs have nothing to extract — spend the budget on real pages.
    targets = [a for a in articles if not is_stub(a.url)][: settings.news_fulltext_items]
    if not targets:
        return 0
    workers = max(1, min(settings.news_fetch_concurrency, len(targets)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="news-text") as pool:
        list(pool.map(_load_fulltext, targets))
    return sum(1 for a in targets if a.fulltext)


# --------------------------------------------------------------------------
# Merge / dedupe
# --------------------------------------------------------------------------
def _url_key(url: str) -> str:
    return url.split("?")[0].rstrip("/").lower()


def cluster(articles: list[Article], threshold: float | None = None) -> list[Article]:
    """Fold near-identical headlines into one article each.

    Wire copy is reprinted verbatim by dozens of outlets. Without this, one
    supply-disruption story is analyzed ten times and raises ten signals; with
    it, the extra copies survive as ``dup_count``/``also_sources``, which is
    itself a usable measure of how loud the story is.

    Input must be newest-first: the first article of a cluster is kept.
    """
    limit = settings.news_dup_threshold if threshold is None else threshold
    kept: list[tuple[Article, set[str]]] = []
    for article in articles:
        key = stems(article.title)
        for existing, existing_key in kept:
            if _similarity(key, existing_key) >= limit:
                existing.dup_count += 1
                if article.source and article.source not in existing.also_sources:
                    existing.also_sources.append(article.source)
                # A copy with a real URL beats a redirect stub: the reader gets
                # a working link and the extractor gets a page to read.
                if is_stub(existing.url) and not is_stub(article.url):
                    existing.url, existing.source = article.url, article.source
                break
        else:
            kept.append((article, key))
    return [article for article, _ in kept]


def search(query: Query) -> list[Article]:
    """Query every active provider and return fresh, deduped, full-text stories."""
    jobs = [(provider, text) for provider in active_providers() for text in provider.variants(query)]
    with ThreadPoolExecutor(max_workers=len(jobs), thread_name_prefix="news-src") as pool:
        batches = list(pool.map(lambda job: job[0].fetch(job[1]), jobs))

    merged: list[Article] = []
    seen: set[str] = set()
    for batch in batches:
        for article in batch:
            key = _url_key(article.url)
            if key in seen:
                continue
            seen.add(key)
            merged.append(article)

    # Undated items can't be verified as recent, so they go with the stale ones.
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.news_max_age_days)
    fresh = [a for a in merged if a.published_at and a.published_at >= cutoff]
    fresh.sort(key=lambda a: a.published_at, reverse=True)  # type: ignore[arg-type,return-value]

    stories = cluster(fresh)[: settings.news_max_items]
    with_text = load_fulltext(stories)
    logger.info(
        "news %s: %d raw -> %d fresh -> %d stories (%d with full text)",
        query,
        len(merged),
        len(fresh),
        len(stories),
        with_text,
    )
    return stories
