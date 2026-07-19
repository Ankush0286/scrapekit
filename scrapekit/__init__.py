"""
ScrapeKit — Enterprise headless scraper SDK.

Quick start
-----------
    import asyncio
    from scrapekit import scrape, scrape_many, ScraperConfig

    # Single URL
    result = asyncio.run(scrape("https://example.com"))
    print(result.markdown)

    # Multiple URLs with custom config
    cfg = ScraperConfig(concurrency=3, firecrawl_style=True)
    results = asyncio.run(scrape_many(["https://a.com", "https://b.com"], cfg=cfg))
    for r in results:
        print(r.url, "OK" if r.ok else r.error)
"""

from .config import ScraperConfig
from .models import ScrapeResult
from .api import scrape, scrape_many, scrape_to_dir

__all__ = [
    "ScraperConfig",
    "ScrapeResult",
    "scrape",
    "scrape_many",
    "scrape_to_dir",
]

__version__ = "1.0.0"
