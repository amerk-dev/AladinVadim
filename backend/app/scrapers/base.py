from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class ScrapeResult:
    price: float | None = None
    currency: str = "RUB"
    in_stock: bool = True
    ok: bool = True
    error: str = ""
    raw: dict = field(default_factory=dict)


class ScrapeError(Exception):
    """A page could not be retrieved. Carries context for the stored result."""

    def __init__(self, message: str, raw: dict | None = None):
        super().__init__(message)
        self.raw = raw or {}


class BaseScraper(ABC):
    """Strategy interface. Each competitor site / mode is a concrete strategy.

    Concrete scrapers only need to implement `fetch`. Add a new site by
    subclassing this and registering it in factory.SCRAPERS.
    """

    scraper_type: str = "base"

    def __init__(self, price_selector: str = "", timeout: float = 15.0):
        self.price_selector = price_selector
        self.timeout = timeout

    @abstractmethod
    def fetch(self, url: str) -> ScrapeResult:  # pragma: no cover - interface
        ...
