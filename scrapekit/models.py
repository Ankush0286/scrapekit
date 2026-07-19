"""
Data model returned by all ScrapeKit public API calls.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ScrapeResult:
    """The result of scraping a single URL.

    Attributes
    ----------
    url:
        The URL that was scraped.
    ok:
        ``True`` if the scrape succeeded.
    markdown:
        The extracted markdown content, or ``None`` on failure.
    error:
        Error message string on failure, ``None`` on success.
    elapsed_s:
        Wall-clock seconds the scrape took (including retries).
    """

    url: str
    ok: bool
    markdown: Optional[str] = None
    error: Optional[str] = None
    elapsed_s: float = 0.0

    def __repr__(self) -> str:  # pragma: no cover
        status = "OK" if self.ok else f"FAIL({self.error})"
        return f"<ScrapeResult {status} url={self.url!r} elapsed={self.elapsed_s:.1f}s>"
