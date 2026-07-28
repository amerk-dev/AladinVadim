from .base import BaseScraper
from .browser import BrowserScraper
from .generic import GenericScraper
from .lemana import LemanaProScraper

# Registry mapping scraper_type -> strategy class (Factory pattern).
# Every entry fetches a real page; there is deliberately no offline/synthetic
# strategy, so a price in the database always came from a live storefront.
SCRAPERS: dict[str, type[BaseScraper]] = {
    "generic": GenericScraper,
    "lemana": LemanaProScraper,
    "browser": BrowserScraper,
}

DEFAULT_SCRAPER = "generic"


def get_scraper(scraper_type: str, price_selector: str = "") -> BaseScraper:
    """Resolve a scraper by name.

    Unknown names raise instead of falling back: a silent fallback would let a
    typo quietly change where a price came from.
    """
    try:
        cls = SCRAPERS[scraper_type]
    except KeyError:
        raise ValueError(
            f"unknown scraper type {scraper_type!r}; expected one of {sorted(SCRAPERS)}"
        ) from None
    return cls(price_selector=price_selector)
