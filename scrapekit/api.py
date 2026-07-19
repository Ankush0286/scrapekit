"""
High-level public API for ScrapeKit.

All three functions are async and return :class:`~scrapekit.models.ScrapeResult`
objects (or lists of them).  They manage browser lifecycle internally so
callers never touch Playwright directly.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from pathlib import Path
from typing import Iterable, List, Optional
from urllib.parse import urlparse

from playwright.async_api import async_playwright

from .browser import render_page
from .config import ScraperConfig
from .models import ScrapeResult
from .monitor import ResourceMonitor
from .parser import parse_html_to_markdown

_LOG = logging.getLogger("scrapekit")

_LAUNCH_ARGS = [
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-blink-features=AutomationControlled",
]


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------

def _slugify(url: str) -> str:
    """Convert a URL to a safe filename stem."""
    parsed = urlparse(url)
    slug = (parsed.netloc + parsed.path).strip("/")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", slug).strip("-").lower()
    return slug or "page"


def _dedupe_urls(urls: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for u in urls:
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


# ---------------------------------------------------------------------------
# Core single-URL logic (internal)
# ---------------------------------------------------------------------------

async def _scrape_one(browser, url: str, cfg: ScraperConfig) -> ScrapeResult:
    """Scrape a single URL with retries; returns a :class:`ScrapeResult`."""
    last_error: Optional[str] = None
    t0 = time.monotonic()

    for attempt in range(cfg.retry_count + 1):
        try:
            html = await render_page(browser, url, cfg, _LOG)
            markdown = await asyncio.to_thread(parse_html_to_markdown, html, url, cfg)
            elapsed = time.monotonic() - t0
            _LOG.info("OK   %s (%.1fs)", url, elapsed)
            return ScrapeResult(url=url, ok=True, markdown=markdown, elapsed_s=elapsed)
        except Exception as exc:
            last_error = str(exc)
            elapsed = time.monotonic() - t0
            _LOG.warning(
                "FAIL %s attempt %s/%s: %s (%.1fs)",
                url, attempt + 1, cfg.retry_count + 1, exc, elapsed,
            )
            if attempt < cfg.retry_count:
                await asyncio.sleep(cfg.retry_backoff_s * (attempt + 1))

    return ScrapeResult(
        url=url,
        ok=False,
        error=last_error,
        elapsed_s=time.monotonic() - t0,
    )


async def _scrape_one_semaphored(
    browser,
    url: str,
    semaphore: asyncio.Semaphore,
    cfg: ScraperConfig,
) -> ScrapeResult:
    async with semaphore:
        return await _scrape_one(browser, url, cfg)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def scrape(url: str, cfg: Optional[ScraperConfig] = None) -> ScrapeResult:
    """
    Scrape a single URL and return a :class:`~scrapekit.models.ScrapeResult`.

    Parameters
    ----------
    url:
        The page to scrape.
    cfg:
        Optional configuration; defaults to :class:`~scrapekit.config.ScraperConfig`.

    Returns
    -------
    ScrapeResult

    Example
    -------
    ::

        import asyncio
        from scrapekit import scrape

        result = asyncio.run(scrape("https://example.com"))
        if result.ok:
            print(result.markdown)
    """
    if cfg is None:
        cfg = ScraperConfig()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=_LAUNCH_ARGS)
        try:
            return await _scrape_one(browser, url, cfg)
        finally:
            await browser.close()


async def scrape_many(
    urls: Iterable[str],
    cfg: Optional[ScraperConfig] = None,
) -> List[ScrapeResult]:
    """
    Scrape multiple URLs concurrently and return a list of results.

    Results are returned in the same order as *urls*.

    Parameters
    ----------
    urls:
        Iterable of URLs to scrape (duplicates are silently dropped).
    cfg:
        Optional configuration; controls concurrency, timeouts, etc.

    Returns
    -------
    list[ScrapeResult]

    Example
    -------
    ::

        import asyncio
        from scrapekit import scrape_many, ScraperConfig

        cfg = ScraperConfig(concurrency=3)
        results = asyncio.run(scrape_many(["https://a.com", "https://b.com"], cfg=cfg))
        for r in results:
            print(r.url, r.ok)
    """
    if cfg is None:
        cfg = ScraperConfig()

    deduped = _dedupe_urls(urls)
    semaphore = asyncio.Semaphore(cfg.concurrency)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=_LAUNCH_ARGS)
        try:
            tasks = [
                _scrape_one_semaphored(browser, url, semaphore, cfg)
                for url in deduped
            ]
            return list(await asyncio.gather(*tasks))
        finally:
            await browser.close()


async def scrape_to_dir(
    urls: Iterable[str],
    output_dir: str | Path = ".",
    cfg: Optional[ScraperConfig] = None,
) -> List[ScrapeResult]:
    """
    Scrape URLs and write each result as a ``.md`` file in *output_dir*.

    The filename is derived from the URL (slugified). Failed scrapes are
    not written to disk.

    Parameters
    ----------
    urls:
        Iterable of URLs to scrape.
    output_dir:
        Directory where ``.md`` files are written. Created if absent.
    cfg:
        Optional configuration.

    Returns
    -------
    list[ScrapeResult]
        Same results as :func:`scrape_many`.

    Example
    -------
    ::

        import asyncio
        from scrapekit import scrape_to_dir

        asyncio.run(scrape_to_dir(
            ["https://example.com"],
            output_dir="/tmp/pages",
        ))
    """
    if cfg is None:
        cfg = ScraperConfig()

    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    monitor: Optional[ResourceMonitor] = None
    if cfg.show_stats:
        monitor = ResourceMonitor(interval=cfg.stats_interval)
        monitor.start()

    try:
        results = await scrape_many(urls, cfg=cfg)
    finally:
        if monitor:
            monitor.stop()

    for result in results:
        if result.ok and result.markdown:
            file_path = out_path / f"{_slugify(result.url)}.md"
            file_path.write_text(result.markdown, encoding="utf-8")
            _LOG.info("saved -> %s", file_path.name)

    if monitor:
        print("\n--- Resource Usage ---")
        print(monitor.summary())

    succeeded = sum(1 for r in results if r.ok)
    failed = len(results) - succeeded
    _LOG.info("Done: %s succeeded, %s failed (of %s)", succeeded, failed, len(results))

    return results
