"""Headless-browser strategy for storefronts that only render prices in JS.

`generic` sends one HTTP request, so a JS-SPA returns a shell with no price
(and the big retailers answer 401/403 outright). This strategy drives a real
Chromium via Playwright, waits for the page to settle and then runs the same
extraction chain on the rendered DOM.

Cost: a browser is launched per page, which is roughly an order of magnitude
slower and heavier than `generic`. Use it only for the links that need it and
leave the rest on `generic`.
"""

import logging

from .base import ScrapeError, ScrapeResult
from .generic import _HEADERS, GenericScraper

logger = logging.getLogger(__name__)

INSTALL_HINT = (
    "playwright is not installed — run "
    "`pip install playwright && python -m playwright install chromium`"
)

# Images/fonts/stylesheets don't carry prices; skipping them cuts page time a lot.
_BLOCKED_RESOURCES = {"image", "media", "font", "stylesheet"}


class BrowserScraper(GenericScraper):
    """Renders the page in headless Chromium, then extracts as `generic` does."""

    scraper_type = "browser"

    def __init__(self, price_selector: str = "", timeout: float = 45.0):
        # Launching a browser and settling a SPA takes far longer than one
        # HTTP round trip, so the plain-request default would always expire.
        super().__init__(price_selector=price_selector, timeout=timeout)

    def _load(self, url: str) -> str:
        try:
            from playwright.sync_api import Error as PlaywrightError
            from playwright.sync_api import TimeoutError as PlaywrightTimeout
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise ScrapeError(INSTALL_HINT) from exc

        timeout_ms = int(self.timeout * 1000)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-dev-shm-usage"],
                )
                try:
                    context = browser.new_context(
                        user_agent=_HEADERS["User-Agent"],
                        locale="ru-RU",
                        extra_http_headers={"Accept-Language": _HEADERS["Accept-Language"]},
                    )
                    context.route(
                        "**/*",
                        lambda route: (
                            route.abort()
                            if route.request.resource_type in _BLOCKED_RESOURCES
                            else route.continue_()
                        ),
                    )
                    page = context.new_page()
                    response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                    status = response.status if response else None
                    if status and status >= 400:
                        raise ScrapeError(f"HTTP {status}", {"status": status})

                    # Prices are usually injected after the initial paint. Give the
                    # network a moment to go quiet, but don't fail if it never does
                    # — many storefronts poll in the background forever.
                    try:
                        page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 8000))
                    except PlaywrightTimeout:
                        logger.debug("browser: %s never reached networkidle, using current DOM", url)

                    if self.price_selector:
                        try:
                            page.wait_for_selector(self.price_selector, timeout=min(timeout_ms, 8000))
                        except PlaywrightTimeout:
                            logger.debug("browser: selector %r never appeared on %s",
                                         self.price_selector, url)
                    return page.content()
                finally:
                    browser.close()
        except ScrapeError:
            raise
        except PlaywrightTimeout as exc:
            logger.warning("browser: %s timed out after %.0fs", url, self.timeout)
            raise ScrapeError(f"page load timed out after {self.timeout:.0f}s") from exc
        except PlaywrightError as exc:
            msg = str(exc).splitlines()[0]
            if "Executable doesn't exist" in str(exc):
                msg = "chromium is not installed — run `python -m playwright install chromium`"
            logger.warning("browser: %s failed: %s", url, msg)
            raise ScrapeError(msg) from exc

    def fetch(self, url: str) -> ScrapeResult:
        result = super().fetch(url)
        if result.ok:
            result.raw.setdefault("rendered", True)
        return result
