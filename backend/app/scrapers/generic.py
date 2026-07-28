import json
import logging
import re

import httpx
from bs4 import BeautifulSoup

from .base import BaseScraper, ScrapeError, ScrapeResult

logger = logging.getLogger(__name__)

# A price-like token: digits with optional grouping/decimal separators.
_PRICE_RE = re.compile(r"\d[\d.,  \s]*\d|\d")
_SPACES_RE = re.compile(r"[\s  ]")
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    ),
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
# schema.org availability values that mean "in stock".
_IN_STOCK_TOKENS = ("instock", "limitedavailability", "onlineonly", "instoreonly", "presale")


def _normalize_number(token: str) -> str | None:
    """Turn a localized price token into a float-parseable string.

    Handles RU ("1 234,50"), EU ("1.234,50"), US ("1,299.00") and plain
    ("1234.5") groupings by treating the right-most separator as decimal.
    """
    t = _SPACES_RE.sub("", token)
    if not t:
        return None
    has_comma, has_dot = "," in t, "." in t
    if has_comma and has_dot:
        if t.rfind(",") > t.rfind("."):        # "1.299,00" -> comma is decimal
            t = t.replace(".", "").replace(",", ".")
        else:                                   # "1,299.00" -> dot is decimal
            t = t.replace(",", "")
    elif has_comma:
        if t.count(",") == 1 and len(t.split(",")[1]) <= 2:
            t = t.replace(",", ".")             # "89,90" -> decimal
        else:
            t = t.replace(",", "")              # "1,299" -> thousands
    elif has_dot:
        parts = t.split(".")
        # Multiple dots, or a single 3-digit trailing group, is thousands grouping.
        if t.count(".") > 1 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 3):
            t = t.replace(".", "")              # "1.299" / "1.299.000" -> thousands
    return t


def parse_price(text) -> float | None:
    if text is None:
        return None
    m = _PRICE_RE.search(str(text))
    if not m:
        return None
    num = _normalize_number(m.group(0))
    if not num:
        return None
    try:
        value = float(num)
    except ValueError:
        return None
    return value if value > 0 else None


def _iter_json_nodes(data):
    """Yield every dict inside a JSON-LD payload (handles lists and @graph)."""
    if isinstance(data, dict):
        yield data
        for value in data.values():
            yield from _iter_json_nodes(value)
    elif isinstance(data, list):
        for item in data:
            yield from _iter_json_nodes(item)


def _from_json_ld(soup: BeautifulSoup) -> ScrapeResult | None:
    """Extract a price from schema.org Product/Offer JSON-LD (most reliable)."""
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = tag.string or tag.get_text() or ""
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        for node in _iter_json_nodes(data):
            offers = node.get("offers") if isinstance(node, dict) else None
            for offer in _iter_json_nodes(offers):
                price = parse_price(offer.get("price") or offer.get("lowPrice"))
                if price is None:
                    continue
                currency = str(offer.get("priceCurrency") or "RUB").upper()
                availability = str(offer.get("availability") or "").lower()
                in_stock = any(tok in availability for tok in _IN_STOCK_TOKENS) if availability else True
                return ScrapeResult(
                    price=price,
                    currency=currency,
                    in_stock=in_stock,
                    ok=True,
                    raw={"source": "json-ld", "availability": availability},
                )
    return None


def _from_meta(soup: BeautifulSoup) -> ScrapeResult | None:
    """Extract a price from Open Graph / microdata meta tags."""
    meta_price = (
        soup.find("meta", attrs={"property": "product:price:amount"})
        or soup.find("meta", attrs={"property": "og:price:amount"})
        or soup.find("meta", attrs={"itemprop": "price"})
    )
    if not meta_price:
        return None
    price = parse_price(meta_price.get("content"))
    if price is None:
        return None
    cur_tag = soup.find("meta", attrs={"property": "product:price:currency"}) or soup.find(
        "meta", attrs={"itemprop": "priceCurrency"}
    )
    currency = str(cur_tag.get("content")).upper() if cur_tag and cur_tag.get("content") else "RUB"
    return ScrapeResult(price=price, currency=currency, ok=True, raw={"source": "meta"})


class GenericScraper(BaseScraper):
    """HTML scraper for server-rendered storefronts.

    Extraction order (most robust first):
      1. schema.org Product/Offer JSON-LD;
      2. Open Graph / microdata price meta tags;
      3. the configured `price_selector`, then common price selectors.

    Note: large retailers (Lemana Pro, Петрович, ВсеИнструменты, …) serve a
    JS-rendered SPA behind anti-bot protection and answer plain requests with
    401/403 — for those use the `browser` scraper, which renders the page.
    This one works on storefronts that return real HTML.

    Subclasses that obtain the HTML differently only override `_load`; the
    extraction chain below is shared.
    """

    scraper_type = "generic"
    default_selectors: list[str] = [
        '[itemprop="price"]',
        'meta[itemprop="price"]',
        '[data-qa="price-value"]',
        ".price",
        ".product-price",
        ".price__value",
    ]

    def _load(self, url: str) -> str:
        """Return the page HTML, or raise ScrapeError."""
        try:
            resp = httpx.get(url, headers=_HEADERS, timeout=self.timeout, follow_redirects=True)
        except httpx.HTTPError as exc:
            logger.warning("%s: request to %s failed: %s", self.scraper_type, url, exc)
            raise ScrapeError(f"request failed: {exc}") from exc

        if resp.status_code in (401, 403, 429):
            raise ScrapeError(
                f"site blocks scraping (HTTP {resp.status_code}) — try the 'browser' "
                "scraper or an official feed",
                {"status": resp.status_code},
            )
        if resp.status_code >= 400:
            raise ScrapeError(f"HTTP {resp.status_code}", {"status": resp.status_code})
        return resp.text

    def _extract(self, html: str, url: str) -> ScrapeResult:
        soup = BeautifulSoup(html, "html.parser")

        structured = _from_json_ld(soup) or _from_meta(soup)
        if structured:
            return structured

        selectors = ([self.price_selector] if self.price_selector else []) + self.default_selectors
        for sel in selectors:
            if not sel:
                continue
            el = soup.select_one(sel)
            if el is None:
                continue
            text = el.get("content") or el.get("data-price") or el.get_text(" ")
            price = parse_price(text)
            if price:
                return ScrapeResult(price=price, ok=True, raw={"source": "selector", "selector": sel})

        logger.info(
            "%s: no price found on %s (tried json-ld, meta, %d selectors)",
            self.scraper_type,
            url,
            len(selectors),
        )
        return ScrapeResult(ok=False, error="price not found on page")

    def fetch(self, url: str) -> ScrapeResult:
        try:
            html = self._load(url)
        except ScrapeError as exc:
            return ScrapeResult(ok=False, error=str(exc), raw=exc.raw)
        return self._extract(html, url)
