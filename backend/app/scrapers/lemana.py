from .generic import GenericScraper


class LemanaProScraper(GenericScraper):
    """Site-specific strategy for Lemana Pro (ex-Leroy Merlin, lemanapro.ru).

    Uses selectors tuned for that storefront on top of the generic parser.
    If the site markup changes, adjust `default_selectors` here only.
    """

    scraper_type = "lemana"
    default_selectors = [
        'meta[itemprop="price"]',
        '[data-qa="price-value"]',
        '[slot="price"]',
        ".ip-price__main",
        ".price__main-value",
    ] + GenericScraper.default_selectors
