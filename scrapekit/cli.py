"""
Command-line interface for ScrapeKit.

Installed as the ``scrapekit`` console script via pyproject.toml.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from .api import scrape_to_dir
from .config import ScraperConfig


def _setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )


def _read_urls_from_file(file_path: Path) -> list[str]:
    urls: list[str] = []
    for line in file_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        urls.append(line)
    return urls


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scrapekit",
        description="ScrapeKit — Enterprise headless scraper",
    )
    parser.add_argument("urls", nargs="*", help="One or more URLs to scrape")
    parser.add_argument("-f", "--file", help="Text file with one URL per line (# comments allowed)")
    parser.add_argument("-o", "--output-dir", default=".", help="Directory to save .md files")
    parser.add_argument("-c", "--concurrency", type=int, default=5)
    parser.add_argument("--timeout-ms", type=int, default=35_000)
    parser.add_argument("--max-scroll-passes", type=int, default=10)
    parser.add_argument("--interaction-passes", type=int, default=3)
    parser.add_argument("--scroll-step-px", type=int, default=500)
    parser.add_argument("--scroll-pause-ms", type=int, default=120)
    parser.add_argument("--interaction-pause-ms", type=int, default=700)
    parser.add_argument("--post-interaction-pause-ms", type=int, default=1_200)
    parser.add_argument("--retry-count", type=int, default=2)
    parser.add_argument("--retry-backoff-s", type=float, default=1.5)
    parser.add_argument("--no-block-resources", action="store_true")
    parser.add_argument("--no-prefer-main", action="store_true")
    parser.add_argument("--no-stats", action="store_true")
    parser.add_argument("--stats-interval", type=float, default=0.5)
    parser.add_argument("--firecrawl-style", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    return parser


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()
    _setup_logging(verbose=args.verbose)

    urls = list(args.urls)
    if args.file:
        file_path = Path(args.file)
        if not file_path.exists():
            print(f"Error: file {args.file!r} not found.", file=sys.stderr)
            sys.exit(1)
        urls.extend(_read_urls_from_file(file_path))

    if not urls:
        print("Error: no URLs provided. Pass URLs as arguments or use --file.", file=sys.stderr)
        sys.exit(1)

    cfg = ScraperConfig(
        concurrency=max(1, args.concurrency),
        timeout_ms=max(5_000, args.timeout_ms),
        max_scroll_passes=max(0, args.max_scroll_passes),
        scroll_step_px=max(100, args.scroll_step_px),
        scroll_pause_ms=max(0, args.scroll_pause_ms),
        interaction_passes=max(0, args.interaction_passes),
        interaction_pause_ms=max(0, args.interaction_pause_ms),
        post_interaction_pause_ms=max(0, args.post_interaction_pause_ms),
        block_resources=not args.no_block_resources,
        prefer_main_content=not args.no_prefer_main,
        show_stats=not args.no_stats,
        stats_interval=max(0.1, args.stats_interval),
        retry_count=max(0, args.retry_count),
        retry_backoff_s=max(0.0, args.retry_backoff_s),
        firecrawl_style=args.firecrawl_style,
    )

    print(f"Scraping {len(urls)} URL(s) — concurrency={cfg.concurrency}")
    asyncio.run(scrape_to_dir(urls, output_dir=args.output_dir, cfg=cfg))


if __name__ == "__main__":
    main()
