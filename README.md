# ScrapeKit

**Enterprise headless scraper SDK.**  
Renders JavaScript, expands accordions/tabs/FAQs, normalises code blocks and ARIA grids, and outputs clean Markdown — all from a single Python import.

---

## Installation

```bash
pip install scrapekit
# Install the Playwright browser (one-time)
playwright install chromium
```

---

## Quick start

### As a library

```python
import asyncio
from scrapekit import scrape, scrape_many, scrape_to_dir, ScraperConfig

# ── Single URL ────────────────────────────────────────────────────────────────
result = asyncio.run(scrape("https://example.com"))
if result.ok:
    print(result.markdown)
else:
    print("Failed:", result.error)

# ── Multiple URLs (concurrent) ────────────────────────────────────────────────
cfg = ScraperConfig(concurrency=3, firecrawl_style=True)
results = asyncio.run(scrape_many(
    ["https://example.com", "https://python.org"],
    cfg=cfg,
))
for r in results:
    print(r.url, "✓" if r.ok else f"✗ {r.error}")

# ── Batch to disk ─────────────────────────────────────────────────────────────
asyncio.run(scrape_to_dir(
    ["https://example.com"],
    output_dir="./pages",
))
# writes ./pages/example-com.md
```

### As a CLI

```bash
# Scrape one page
scrapekit https://example.com

# Scrape from a file, save to a directory
scrapekit -f urls.txt -o ./output --concurrency 8

# Firecrawl-style link preservation, verbose logging
scrapekit https://example.com --firecrawl-style --verbose
```

---

## API reference

### `scrape(url, cfg=None) → ScrapeResult`

Scrape a single URL. Manages a browser instance internally.

### `scrape_many(urls, cfg=None) → list[ScrapeResult]`

Scrape multiple URLs concurrently (respects `cfg.concurrency`). Results are returned in input order. Duplicates are silently dropped.

### `scrape_to_dir(urls, output_dir=".", cfg=None) → list[ScrapeResult]`

Same as `scrape_many` but writes each successful result to `<output_dir>/<slug>.md`. Optionally prints CPU/memory stats.

---

### `ScrapeResult`

| Attribute | Type | Description |
|-----------|------|-------------|
| `url` | `str` | URL that was scraped |
| `ok` | `bool` | `True` on success |
| `markdown` | `str \| None` | Extracted content |
| `error` | `str \| None` | Error message on failure |
| `elapsed_s` | `float` | Wall-clock time including retries |

---

### `ScraperConfig`

All fields are keyword-only with sensible defaults:

| Field | Default | Description |
|-------|---------|-------------|
| `concurrency` | `5` | Max parallel pages |
| `timeout_ms` | `35000` | Navigation timeout (ms) |
| `max_scroll_passes` | `10` | Scroll passes for lazy content |
| `scroll_step_px` | `500` | Pixels per scroll step |
| `scroll_pause_ms` | `120` | Pause between steps (ms) |
| `interaction_passes` | `3` | Accordion/tab expansion rounds |
| `interaction_pause_ms` | `700` | Pause between expansion rounds (ms) |
| `post_interaction_pause_ms` | `1200` | Settle time after interactions (ms) |
| `block_resources` | `True` | Block images/fonts/media |
| `prefer_main_content` | `True` | Extract `<main>`/`<article>` over full `<body>` |
| `retry_count` | `2` | Retries on failure |
| `retry_backoff_s` | `1.5` | Backoff multiplier (seconds) |
| `firecrawl_style` | `False` | Preserve block-level link context |
| `show_stats` | `True` | Print CPU/memory summary (CLI / `scrape_to_dir`) |
| `stats_interval` | `0.5` | Seconds between resource samples |

---

## Output format

Each scraped page is a Markdown file with a YAML front-matter block:

```markdown
---
title: "Example Domain"
description: "This domain is for use in illustrative examples."
source_url: https://example.com
scraped_at: 2024-06-01 12:00:00 UTC
canonical_url: "https://example.com/"
---

# Example Domain

This domain is for use in illustrative examples in documents. ...
```

---

## CLI reference

```
usage: scrapekit [-h] [-f FILE] [-o OUTPUT_DIR] [-c CONCURRENCY]
                 [--timeout-ms TIMEOUT_MS] [--max-scroll-passes N]
                 [--interaction-passes N] [--scroll-step-px N]
                 [--scroll-pause-ms N] [--interaction-pause-ms N]
                 [--post-interaction-pause-ms N]
                 [--retry-count N] [--retry-backoff-s S]
                 [--no-block-resources] [--no-prefer-main]
                 [--no-stats] [--stats-interval S]
                 [--firecrawl-style] [--verbose]
                 [urls ...]
```

---

## License

MIT
