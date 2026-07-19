"""
Integration tests for scrapekit.api using a mocked Playwright browser.

These tests verify orchestration logic (retries, concurrency, file saving)
without launching a real browser.
"""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from scrapekit import ScraperConfig, scrape, scrape_many, scrape_to_dir
from scrapekit.models import ScrapeResult

_SAMPLE_HTML = """
<html>
  <head><title>Mock Page</title></head>
  <body><main><h1>Hello</h1><p>World</p></main></body>
</html>
"""

_PATCHED_RENDER = "scrapekit.api.render_page"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_render_mock(html: str = _SAMPLE_HTML):
    """Return an AsyncMock that returns *html*."""
    return AsyncMock(return_value=html)


# ---------------------------------------------------------------------------
# scrape()
# ---------------------------------------------------------------------------

class TestScrape:
    @pytest.mark.asyncio
    async def test_ok_result(self):
        with patch(_PATCHED_RENDER, _make_render_mock()):
            result = await scrape("https://example.com")

        assert isinstance(result, ScrapeResult)
        assert result.ok is True
        assert result.markdown is not None
        assert "Hello" in result.markdown
        assert result.error is None
        assert result.elapsed_s >= 0

    @pytest.mark.asyncio
    async def test_failure_returns_error(self):
        boom = AsyncMock(side_effect=RuntimeError("network error"))
        cfg = ScraperConfig(retry_count=0)
        with patch(_PATCHED_RENDER, boom):
            result = await scrape("https://example.com", cfg=cfg)

        assert result.ok is False
        assert result.markdown is None
        assert "network error" in result.error

    @pytest.mark.asyncio
    async def test_retries_on_failure(self):
        call_count = 0

        async def flaky(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise RuntimeError("transient")
            return _SAMPLE_HTML

        cfg = ScraperConfig(retry_count=3, retry_backoff_s=0.0)
        with patch(_PATCHED_RENDER, flaky):
            result = await scrape("https://example.com", cfg=cfg)

        assert result.ok is True
        assert call_count == 3


# ---------------------------------------------------------------------------
# scrape_many()
# ---------------------------------------------------------------------------

class TestScrapeMany:
    @pytest.mark.asyncio
    async def test_multiple_urls(self):
        with patch(_PATCHED_RENDER, _make_render_mock()):
            results = await scrape_many(
                ["https://a.com", "https://b.com", "https://c.com"],
                cfg=ScraperConfig(concurrency=2),
            )

        assert len(results) == 3
        assert all(r.ok for r in results)

    @pytest.mark.asyncio
    async def test_deduplication(self):
        with patch(_PATCHED_RENDER, _make_render_mock()) as mock_render:
            results = await scrape_many(
                ["https://a.com", "https://a.com", "https://a.com"],
            )
        # Only one unique URL should be scraped
        assert len(results) == 1

    @pytest.mark.asyncio
    async def test_empty_input(self):
        with patch(_PATCHED_RENDER, _make_render_mock()):
            results = await scrape_many([])
        assert results == []

    @pytest.mark.asyncio
    async def test_partial_failure(self):
        urls = ["https://good.com", "https://bad.com", "https://also-good.com"]
        call = 0

        async def sometimes_fail(*args, **kwargs):
            nonlocal call
            call += 1
            if call == 2:
                raise RuntimeError("bad site")
            return _SAMPLE_HTML

        cfg = ScraperConfig(retry_count=0)
        with patch(_PATCHED_RENDER, sometimes_fail):
            results = await scrape_many(urls, cfg=cfg)

        oks = [r for r in results if r.ok]
        fails = [r for r in results if not r.ok]
        assert len(oks) == 2
        assert len(fails) == 1


# ---------------------------------------------------------------------------
# scrape_to_dir()
# ---------------------------------------------------------------------------

class TestScrapeToDir:
    @pytest.mark.asyncio
    async def test_writes_files(self, tmp_path: Path):
        with patch(_PATCHED_RENDER, _make_render_mock()):
            results = await scrape_to_dir(
                ["https://example.com"],
                output_dir=tmp_path,
                cfg=ScraperConfig(show_stats=False),
            )

        md_files = list(tmp_path.glob("*.md"))
        assert len(md_files) == 1
        content = md_files[0].read_text()
        assert "Hello" in content

    @pytest.mark.asyncio
    async def test_failed_not_written(self, tmp_path: Path):
        boom = AsyncMock(side_effect=RuntimeError("oops"))
        cfg = ScraperConfig(retry_count=0, show_stats=False)
        with patch(_PATCHED_RENDER, boom):
            results = await scrape_to_dir(
                ["https://example.com"],
                output_dir=tmp_path,
                cfg=cfg,
            )

        assert list(tmp_path.glob("*.md")) == []
        assert results[0].ok is False

    @pytest.mark.asyncio
    async def test_creates_output_dir(self, tmp_path: Path):
        new_dir = tmp_path / "nested" / "output"
        with patch(_PATCHED_RENDER, _make_render_mock()):
            await scrape_to_dir(
                ["https://example.com"],
                output_dir=new_dir,
                cfg=ScraperConfig(show_stats=False),
            )
        assert new_dir.exists()


# ---------------------------------------------------------------------------
# ScraperConfig immutability
# ---------------------------------------------------------------------------

class TestScraperConfig:
    def test_frozen(self):
        cfg = ScraperConfig()
        with pytest.raises((AttributeError, TypeError)):
            cfg.concurrency = 99  # type: ignore[misc]

    def test_custom_values(self):
        cfg = ScraperConfig(concurrency=10, timeout_ms=5000, firecrawl_style=True)
        assert cfg.concurrency == 10
        assert cfg.timeout_ms == 5000
        assert cfg.firecrawl_style is True
