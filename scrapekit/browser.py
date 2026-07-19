"""
Low-level Playwright helpers used by the ScrapeKit rendering pipeline.

These are intentionally internal; callers should use the high-level
functions in :mod:`scrapekit.api`.
"""

from __future__ import annotations

import logging
import re

from playwright.async_api import Browser, BrowserContext, Page

from .config import ScraperConfig

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}

_STEALTH_SCRIPT = """
(() => {
  Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
  Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
  Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
  window.navigator.chrome = { runtime: {} };
})();
"""

# Prevents the accordion-expander from clicking navigation / conversion buttons
_DANGEROUS_TEXT_RE = re.compile(
    r"\b("
    r"login|sign[\s\-]?in|sign[\s\-]?up|register|"
    r"buy now|add to cart|checkout|"
    r"request demo|book demo|contact sales|"
    r"accept cookies|reject cookies|cookie settings|"
    r"free trial|start trial|start free|"
    r"open in new tab|external link"
    r")\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Context creation
# ---------------------------------------------------------------------------

async def _block_heavy_resources(route) -> None:
    if route.request.resource_type in _BLOCKED_RESOURCE_TYPES:
        await route.abort()
    else:
        await route.continue_()


async def create_context(browser: Browser, cfg: ScraperConfig) -> BrowserContext:
    """Create a stealth Playwright browser context."""
    context = await browser.new_context(
        user_agent=cfg.browser_user_agent,
        viewport={"width": 1920, "height": 1080},
        device_scale_factor=1,
        is_mobile=False,
        has_touch=False,
    )
    await context.add_init_script(_STEALTH_SCRIPT)
    if cfg.block_resources:
        await context.route("**/*", _block_heavy_resources)
    return context


# ---------------------------------------------------------------------------
# Navigation
# ---------------------------------------------------------------------------

async def safe_goto(page: Page, url: str, timeout_ms: int, logger: logging.Logger) -> None:
    """Navigate to *url*, falling back from domcontentloaded → load on error."""
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    except Exception as exc:
        logger.debug("goto domcontentloaded failed for %s: %s", url, exc)
        try:
            await page.goto(url, wait_until="load", timeout=timeout_ms)
        except Exception as exc2:
            logger.debug("goto load failed for %s: %s", url, exc2)


# ---------------------------------------------------------------------------
# Scrolling (triggers lazy-loaded content)
# ---------------------------------------------------------------------------

async def auto_scroll(page: Page, max_passes: int, step_px: int, pause_ms: int) -> None:
    """Scroll the page incrementally to trigger lazy-loaded elements."""
    last_height = 0
    for _ in range(max_passes):
        try:
            height = await page.evaluate("document.body ? document.body.scrollHeight : 0")
        except Exception:
            height = 0

        if height <= last_height and last_height > 0:
            break
        last_height = height

        try:
            await page.evaluate("(step) => window.scrollBy(0, step)", step_px)
        except Exception:
            break

        await page.wait_for_timeout(pause_ms)

    try:
        await page.evaluate("window.scrollTo(0, 0)")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# DOM normalization (code blocks, ARIA grids → native HTML)
# ---------------------------------------------------------------------------

async def normalize_dom(page: Page, logger: logging.Logger) -> None:
    """Normalize syntax-highlighted code blocks and ARIA grids to plain HTML."""
    try:
        await page.evaluate(r"""() => {
            const codeSelectors = [
                'pre', '.prism-code', '.highlight', '[data-rehype-pretty-code-figure]',
                'div.code-block', '[class*="language-"]', '[data-language]',
            ];
            document.querySelectorAll(codeSelectors.join(', ')).forEach(el => {
                if (el.dataset.normalized) return;
                const isBlock = el.tagName === 'PRE' || window.getComputedStyle(el).display !== 'inline';
                if (!isBlock) return;
                const lang = (
                    el.dataset.language ||
                    (el.className.match(/language-([a-z0-9_+-]+)/i) || [])[1] ||
                    ''
                ).toLowerCase();
                const rawText = el.innerText;
                if (!rawText || !rawText.trim()) return;
                const cleanPre = document.createElement('pre');
                cleanPre.dataset.normalized = 'true';
                if (lang) cleanPre.setAttribute('data-language', lang);
                cleanPre.textContent = rawText.replace(/\n{3,}/g, '\n\n').trim();
                el.replaceWith(cleanPre);
            });

            document.querySelectorAll('[role="table"], [role="grid"]').forEach(grid => {
                if (grid.dataset.normalized) return;
                const table = document.createElement('table');
                grid.querySelectorAll('[role="row"]').forEach(row => {
                    const tr = document.createElement('tr');
                    row.querySelectorAll(
                        '[role="columnheader"], [role="cell"], [role="gridcell"]'
                    ).forEach(cell => {
                        const isHeader = cell.getAttribute('role') === 'columnheader';
                        const td = document.createElement(isHeader ? 'th' : 'td');
                        td.innerHTML = cell.innerHTML;
                        tr.appendChild(td);
                    });
                    if (tr.children.length > 0) table.appendChild(tr);
                });
                if (table.children.length > 0) {
                    table.dataset.normalized = 'true';
                    grid.replaceWith(table);
                }
            });
        }""")
    except Exception as exc:
        logger.debug("normalize_dom failed: %s", exc)


# ---------------------------------------------------------------------------
# Interactive expansion (accordions, tabs, disclosure widgets)
# ---------------------------------------------------------------------------

async def expand_interactives(page: Page, cfg: ScraperConfig, logger: logging.Logger) -> None:
    """
    Three-phase expansion strategy:

    1. Static CSS reveal — override display/max-height/opacity without clicking.
    2. Click-based passes — simulate real user interactions on triggers.
    3. Post-click reveal — force-show any panels that opened but stayed hidden.
    """

    # ------------------------------------------------------------------
    # Phase 1: static reveal
    # ------------------------------------------------------------------
    try:
        await page.evaluate(r"""() => {
            const forceVisible = (el) => {
                el.style.setProperty('display',    'block',   'important');
                el.style.setProperty('max-height', 'none',    'important');
                el.style.setProperty('height',     'auto',    'important');
                el.style.setProperty('overflow',   'visible', 'important');
                el.style.setProperty('opacity',    '1',       'important');
                el.style.setProperty('visibility', 'visible', 'important');
                el.removeAttribute('hidden');
            };

            document.querySelectorAll('details:not([open])').forEach(el => el.open = true);
            document.querySelectorAll('.collapse:not(.show)').forEach(el => {
                el.classList.add('show');
                forceVisible(el);
            });
            document.querySelectorAll('[aria-controls]').forEach(trigger => {
                const panelId = trigger.getAttribute('aria-controls');
                if (!panelId) return;
                panelId.split(/[ \t]+/).forEach(id => {
                    const panel = document.getElementById(id);
                    if (panel) forceVisible(panel);
                });
            });
            document.querySelectorAll(
                '[class*="accordion"] [class*="content"], ' +
                '[class*="accordion"] [class*="body"], ' +
                '[class*="faq"] [class*="answer"], ' +
                '[class*="faq"] [class*="content"]'
            ).forEach(el => {
                const s = window.getComputedStyle(el);
                if (s.maxHeight === '0px' || s.maxHeight === '0') forceVisible(el);
            });
            document.querySelectorAll('[data-state="closed"], [data-state="inactive"]').forEach(el => {
                const tag  = (el.tagName || '').toLowerCase();
                const role = (el.getAttribute('role') || '').toLowerCase();
                if (tag === 'button' || role === 'button') return;
                if (!el.textContent || !el.textContent.trim()) return;
                forceVisible(el);
            });
        }""")
    except Exception as exc:
        logger.debug("Phase 1 (static reveal) failed: %s", exc)

    try:
        await page.wait_for_load_state("networkidle", timeout=6_000)
    except Exception:
        pass
    await page.wait_for_timeout(2_500)

    # ------------------------------------------------------------------
    # Phase 2: click-based expansion passes
    # ------------------------------------------------------------------
    for pass_idx in range(cfg.interaction_passes):
        try:
            changed = await page.evaluate(
                r"""(dangerReSrc) => {
                    const dangerousRe = new RegExp(dangerReSrc, 'i');
                    const clicked = [];

                    const visible = (el) => {
                        try {
                            const s = window.getComputedStyle(el);
                            if (s.display === 'none' || s.visibility === 'hidden' ||
                                    parseFloat(s.opacity) < 0.1) return false;
                            const r = el.getBoundingClientRect();
                            return r.width > 0 && r.height > 0;
                        } catch(e) { return false; }
                    };
                    const textOf = (el) =>
                        (el.innerText || el.textContent || '')
                            .replace(/[ \t\n\r]+/g, ' ').trim().slice(0, 300);
                    const alreadyExpanded = (el) => {
                        if (el.tagName === 'DETAILS') return el.open;
                        return el.getAttribute('aria-expanded') === 'true';
                    };
                    const isStructurallyDangerous = (el) => {
                        const href    = (el.getAttribute('href') || '').trim();
                        const target  = (el.getAttribute('target') || '').toLowerCase();
                        const tag     = (el.tagName || '').toLowerCase();
                        const role    = (el.getAttribute('role') || '').toLowerCase();
                        const onclick = (el.getAttribute('onclick') || '').toLowerCase();
                        if (href && !href.startsWith('#') && !href.startsWith('javascript')) return true;
                        if (target === '_blank') return true;
                        if (['a', 'input', 'select', 'textarea'].includes(tag) && !(href.startsWith('#'))) return true;
                        if (role === 'link') return true;
                        if (onclick && /location\.href|window\.open|history\.push|navigate\(/.test(onclick)) return true;
                        return false;
                    };
                    const isFullyDangerous = (el, text) =>
                        isStructurallyDangerous(el) || dangerousRe.test(text);

                    document.querySelectorAll('[role="tab"]:not([aria-selected="true"])').forEach(el => {
                        try {
                            if (!visible(el)) return;
                            const text = textOf(el);
                            if (isFullyDangerous(el, text)) return;
                            el.click();
                            clicked.push('tab:' + text.slice(0, 50));
                        } catch(e) {}
                    });
                    document.querySelectorAll('details:not([open]) > summary').forEach(el => {
                        try {
                            if (!visible(el)) return;
                            if (isStructurallyDangerous(el)) return;
                            el.click();
                            clicked.push('summary:' + textOf(el).slice(0, 50));
                        } catch(e) {}
                    });
                    document.querySelectorAll('[aria-expanded="false"]').forEach(el => {
                        try {
                            if (!visible(el)) return;
                            if (isStructurallyDangerous(el)) return;
                            if (alreadyExpanded(el)) return;
                            el.click();
                            clicked.push('aria:' + textOf(el).slice(0, 50));
                        } catch(e) {}
                    });

                    const fwSelectors = [
                        '.accordion-button.collapsed',
                        '[data-bs-toggle="collapse"]:not([aria-expanded="false"])',
                        '[data-toggle="collapse"]:not([aria-expanded="false"])',
                        '.faq-question:not(.active):not(.open)',
                        '.faq-item__question:not(.active)',
                        '.accordion-title:not(.active):not(.open)',
                        '.accordion-header:not(.active)',
                        '[class*="accordion"][class*="trigger"]:not(.active)',
                        '[class*="accordion"][class*="button"]:not(.active)',
                        '[class*="faq"][class*="trigger"]:not(.active)',
                        '[class*="faq"][class*="question"]:not(.active)',
                        '[class*="faq"][class*="title"]:not(.active)',
                        '[class*="collapse"][class*="toggle"]:not(.active)',
                    ];
                    document.querySelectorAll(fwSelectors.join(',')).forEach(el => {
                        try {
                            if (!visible(el)) return;
                            const text = textOf(el);
                            if (isFullyDangerous(el, text)) return;
                            if (alreadyExpanded(el)) return;
                            el.click();
                            clicked.push('fw:' + text.slice(0, 50));
                        } catch(e) {}
                    });
                    document.querySelectorAll(
                        'button[data-state="closed"], button[data-state="inactive"], ' +
                        '[role="button"][data-state="closed"], [role="button"][data-state="inactive"]'
                    ).forEach(el => {
                        try {
                            if (!visible(el)) return;
                            if (isStructurallyDangerous(el)) return;
                            if (alreadyExpanded(el)) return;
                            el.click();
                            clicked.push('radix:' + textOf(el).slice(0, 50));
                        } catch(e) {}
                    });
                    document.querySelectorAll(
                        '[data-open="false"], [data-expanded="false"], ' +
                        '[data-collapsed="true"], [aria-selected="false"][role="tab"]'
                    ).forEach(el => {
                        try {
                            if (!visible(el)) return;
                            const text = textOf(el);
                            if (isFullyDangerous(el, text)) return;
                            if (alreadyExpanded(el)) return;
                            el.click();
                            clicked.push('custom:' + text.slice(0, 50));
                        } catch(e) {}
                    });
                    return clicked.length;
                }""",
                _DANGEROUS_TEXT_RE.pattern,
            )
        except Exception as exc:
            logger.debug("Interaction pass %s failed: %s", pass_idx + 1, exc)
            changed = 0

        logger.debug(
            "Interaction pass %s/%s: %s element(s) expanded",
            pass_idx + 1, cfg.interaction_passes, changed,
        )
        if changed == 0:
            break
        await page.wait_for_timeout(cfg.interaction_pause_ms)

    await page.wait_for_timeout(cfg.post_interaction_pause_ms)

    # ------------------------------------------------------------------
    # Phase 3: post-click force reveal
    # ------------------------------------------------------------------
    try:
        await page.evaluate(r"""() => {
            const forceVisible = (el) => {
                el.style.setProperty('display',    'block',   'important');
                el.style.setProperty('max-height', 'none',    'important');
                el.style.setProperty('height',     'auto',    'important');
                el.style.setProperty('overflow',   'visible', 'important');
                el.style.setProperty('opacity',    '1',       'important');
                el.style.setProperty('visibility', 'visible', 'important');
                el.removeAttribute('hidden');
            };

            document.querySelectorAll('[aria-expanded="true"]').forEach(trigger => {
                const controls = (trigger.getAttribute('aria-controls') || '').trim();
                if (!controls) return;
                controls.split(/[ \t]+/).forEach(id => {
                    const panel = document.getElementById(id);
                    if (panel) forceVisible(panel);
                });
            });
            document.querySelectorAll('[aria-labelledby]').forEach(panel => {
                const labelId = (panel.getAttribute('aria-labelledby') || '').trim();
                if (!labelId) return;
                const label = document.getElementById(labelId);
                if (label && label.getAttribute('aria-expanded') === 'true') forceVisible(panel);
            });
            document.querySelectorAll('.collapse:not(.show)').forEach(el => {
                el.classList.add('show');
                forceVisible(el);
            });
            document.querySelectorAll('*').forEach(el => {
                try {
                    const s = window.getComputedStyle(el);
                    const mh = parseFloat(s.maxHeight);
                    const h  = parseFloat(s.height);
                    if ((mh === 0 || h === 0) && el.textContent && el.textContent.trim().length > 10) {
                        forceVisible(el);
                    }
                } catch(e) {}
            });
            document.querySelectorAll('[aria-hidden="true"]').forEach(el => {
                if (el.textContent && el.textContent.trim().length > 0)
                    el.removeAttribute('aria-hidden');
            });
            document.querySelectorAll('[data-state="closed"], [data-state="inactive"]').forEach(el => {
                try {
                    const tag  = (el.tagName || '').toLowerCase();
                    const role = (el.getAttribute('role') || '').toLowerCase();
                    if (tag === 'button' || role === 'button') return;
                    if (!el.textContent || !el.textContent.trim()) return;
                    forceVisible(el);
                } catch(e) {}
            });
            document.querySelectorAll('*').forEach(el => {
                try {
                    const s = window.getComputedStyle(el);
                    if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) {
                        if (s.position === 'absolute' || s.position === 'fixed') return;
                        if (!el.textContent || !el.textContent.trim()) return;
                        el.style.setProperty('display',    'block',   'important');
                        el.style.setProperty('visibility', 'visible', 'important');
                        el.style.setProperty('opacity',    '1',       'important');
                        el.style.setProperty('height',     'auto',    'important');
                        el.style.setProperty('max-height', 'none',    'important');
                        el.style.setProperty('overflow',   'visible', 'important');
                        el.removeAttribute('hidden');
                    }
                } catch(e) {}
            });
        }""")
    except Exception as exc:
        logger.debug("Phase 3 (post-click reveal) failed: %s", exc)


async def stabilize_dynamic_text(page: Page) -> None:
    """Wait for network idle and a short settle period for dynamic text."""
    try:
        await page.wait_for_load_state("networkidle", timeout=8_000)
    except Exception:
        pass
    await page.wait_for_timeout(1_200)


async def render_page(browser: Browser, url: str, cfg: ScraperConfig, logger: logging.Logger) -> str:
    """
    Full render pipeline for a single URL.

    Returns the fully-expanded rendered HTML string.
    """
    context = await create_context(browser, cfg)
    page = await context.new_page()
    try:
        await safe_goto(page, url, cfg.timeout_ms, logger)
        await auto_scroll(page, cfg.max_scroll_passes, cfg.scroll_step_px, cfg.scroll_pause_ms)
        await expand_interactives(page, cfg, logger)
        await stabilize_dynamic_text(page)
        await normalize_dom(page, logger)
        return await page.content()
    finally:
        await context.close()
