"""
Configuration dataclass for ScrapeKit.

All fields are keyword-only and have sensible defaults so callers only need
to override what they care about.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ScraperConfig:
    """Immutable configuration object for the scraper.

    Parameters
    ----------
    concurrency:
        Maximum number of pages scraped in parallel.
    timeout_ms:
        Navigation timeout per page in milliseconds.
    max_scroll_passes:
        How many scroll increments to perform for lazy-loaded content.
    scroll_step_px:
        Pixels scrolled per step.
    scroll_pause_ms:
        Milliseconds to wait between scroll steps.
    interaction_passes:
        How many rounds of accordion/tab expansion to run.
    interaction_pause_ms:
        Pause between expansion passes (ms).
    post_interaction_pause_ms:
        Settle time after all interactions (ms).
    block_resources:
        When True, images / fonts / media are blocked to speed up loading.
    prefer_main_content:
        Extract ``<main>`` / ``<article>`` instead of the full ``<body>``.
    retry_count:
        Number of retries on failure (0 = no retries).
    retry_backoff_s:
        Seconds between retry attempts (multiplied by attempt number).
    firecrawl_style:
        Preserve block-level links mapped down to their inner content.
    browser_user_agent:
        User-agent string sent by the headless browser.
    show_stats:
        Print CPU / memory usage summary after a :func:`scrape_to_dir` run.
    stats_interval:
        Seconds between resource-usage samples.
    """

    concurrency: int = 5
    timeout_ms: int = 35_000
    max_scroll_passes: int = 10
    scroll_step_px: int = 500
    scroll_pause_ms: int = 120
    interaction_passes: int = 3
    interaction_pause_ms: int = 700
    post_interaction_pause_ms: int = 1_200
    block_resources: bool = True
    prefer_main_content: bool = True
    retry_count: int = 2
    retry_backoff_s: float = 1.5
    firecrawl_style: bool = False
    browser_user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
    show_stats: bool = True
    stats_interval: float = 0.5
