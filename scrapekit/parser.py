"""
HTML-to-Markdown conversion pipeline.

The entry point for callers is :func:`parse_html_to_markdown`; everything
else in this module is an implementation detail.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from .config import ScraperConfig

# ---------------------------------------------------------------------------
# Selectors stripped before conversion
# ---------------------------------------------------------------------------

_BASE_STRIP_SELECTORS = [
    "script",
    "style",
    "noscript",
    "template",
    "svg[aria-hidden='true']",
    "svg:not([aria-label]):not([title])",
    "[role='tooltip']",
    ".tippy-box",
    "[data-tippy-root]",
    "[aria-live='polite'][data-testid*='toast' i]",
    "[aria-live='assertive'][data-testid*='toast' i]",
    "#gdpr-banner",
    ".cookie-banner",
    "[id*='cookie' i]",
]

_NOISE_SELECTORS = [
    "form[method='post'] [type='submit']",
]


# ---------------------------------------------------------------------------
# Metadata extraction
# ---------------------------------------------------------------------------

def get_metadata(soup: BeautifulSoup, url: str) -> dict:
    """Extract page title, description, canonical URL, and scrape timestamp."""
    title = (
        soup.title.string.strip()
        if soup.title and soup.title.string
        else urlparse(url).netloc
    )

    desc_tag = (
        soup.find("meta", attrs={"name": "description"})
        or soup.find("meta", attrs={"property": "og:description"})
        or soup.find("meta", attrs={"name": "twitter:description"})
    )
    desc = ""
    if desc_tag and getattr(desc_tag, "attrs", None):
        desc = re.sub(r"\s+", " ", desc_tag.get("content", "")).strip()

    canonical = ""
    canonical_tag = soup.find(
        "link",
        attrs={"rel": lambda v: v and "canonical" in (v if isinstance(v, list) else [v])},
    )
    if canonical_tag and getattr(canonical_tag, "attrs", None):
        canonical = canonical_tag.get("href", "").strip()

    return {
        "title": title,
        "description": desc,
        "url": url,
        "canonical": canonical,
        "scraped_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    }


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------

def resolve_url(href: str, base_url: str) -> str:
    """Resolve *href* against *base_url*; return empty string for non-HTTP schemes."""
    if not href:
        return ""
    href = href.strip()
    if href.startswith(("javascript:", "mailto:", "#", "tel:")):
        return ""
    if href.startswith("http://") or href.startswith("https://"):
        return href
    return urljoin(base_url, href)


# ---------------------------------------------------------------------------
# Tree cleaning
# ---------------------------------------------------------------------------

def is_outside_main(el: Tag, main_node: Tag) -> bool:
    """Return True if *el* is not a descendant of *main_node*."""
    if not el or el is main_node:
        return False
    for p in el.parents:
        if p is main_node:
            return False
    return True


def clean_tree(soup: BeautifulSoup, node: Tag) -> None:
    """Remove noise elements from *node* in-place."""
    for selector in _BASE_STRIP_SELECTORS:
        for el in node.select(selector):
            try:
                el.decompose()
            except Exception:
                pass

    for selector in _NOISE_SELECTORS:
        for el in node.select(selector):
            try:
                if getattr(el, "attrs", None) is not None:
                    el.decompose()
            except Exception:
                pass

    for iframe in list(node.find_all("iframe")):
        if getattr(iframe, "attrs", None) is None:
            continue
        src = iframe.get("src", "").strip()
        title = iframe.get("title", "Embedded content").strip()
        if src:
            replacement = soup.new_tag("p")
            replacement.string = f"[{title}]({src})"
            iframe.replace_with(replacement)
        else:
            iframe.decompose()

    for svg in list(node.find_all("svg")):
        if getattr(svg, "attrs", None) is None:
            continue
        label = svg.get("aria-label") or svg.get("title")
        if label:
            replacement = soup.new_tag("span")
            replacement.string = f" {label} "
            svg.replace_with(replacement)
        else:
            svg.decompose()

    for icon in list(node.find_all(["i", "span"])):
        if getattr(icon, "attrs", None) is None:
            continue
        classes = icon.get("class", [])
        class_str = " ".join(classes) if isinstance(classes, list) else str(classes)
        if "icon" in class_str.lower() or "fa-" in class_str.lower():
            label = icon.get("aria-label") or icon.get("title")
            if label:
                replacement = soup.new_tag("span")
                replacement.string = f" {label} "
                icon.replace_with(replacement)
            else:
                icon.decompose()

    for c in node.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()


# ---------------------------------------------------------------------------
# Text quality helpers
# ---------------------------------------------------------------------------

def is_garbage_text(text: str) -> bool:
    text = text.strip()
    if not text:
        return True
    if len(text) == 1 and not text.isalnum():
        return True
    if len(text) > 100 and " " not in text:
        return True
    if text.count("{") > 4 and text.count("}") > 4:
        return True
    return False


# ---------------------------------------------------------------------------
# Inline rendering
# ---------------------------------------------------------------------------

def render_inline(node, base_url: str = "") -> str:
    """Recursively render an inline HTML node to markdown."""
    if isinstance(node, NavigableString):
        return re.sub(r"\s+", " ", str(node))
    if not isinstance(node, Tag):
        return ""

    name = node.name.lower()

    if name in ("strong", "b"):
        return f"**{''.join(render_inline(c, base_url) for c in node.children).strip()}**"
    if name in ("em", "i"):
        return f"*{''.join(render_inline(c, base_url) for c in node.children).strip()}*"
    if name == "code":
        return f"`{node.get_text().strip()}`"
    if name == "a":
        inner = "".join(render_inline(c, base_url) for c in node.children).strip()
        href = resolve_url(node.get("href", "") or node.get("data-href", ""), base_url)
        return f"[{inner}]({href})" if href and inner else inner
    if name == "img":
        src = resolve_url(node.get("src", "") or node.get("data-src", ""), base_url)
        alt = (node.get("alt") or node.get("aria-label") or node.get("title") or "").strip()
        if not src:
            return ""
        return f"![{alt}]({src})"
    if name == "br":
        return "  \n"

    return "".join(render_inline(c, base_url) for c in node.children)


# ---------------------------------------------------------------------------
# Block rendering
# ---------------------------------------------------------------------------

def render_list(list_node: Tag, base_url: str = "", depth: int = 0, active_link: str = "") -> list[str]:
    ordered = list_node.name.lower() == "ol"
    indent = "  " * depth
    items: list[str] = []

    for idx, li in enumerate(list_node.find_all("li", recursive=False), start=1):
        nested_lists = li.find_all(["ul", "ol"], recursive=False)
        for nl in nested_lists:
            nl.extract()

        text = "".join(render_inline(c, base_url) for c in li.children).strip()
        if text:
            if active_link and "](" not in text:
                text = f"[{text}]({active_link})"
            prefix = f"{idx}." if ordered else "-"
            items.append(f"{indent}{prefix} {text}")

        for nl in nested_lists:
            items.extend(render_list(nl, base_url, depth + 1, active_link))

    return items


def render_table(table: Tag, base_url: str = "") -> list[str]:
    rows: list[list[str]] = []
    for tr in table.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        row = [
            re.sub(r"\s+", " ", "".join(render_inline(c, base_url) for c in cell)).strip()
            for cell in cells
        ]
        if row and any(r for r in row):
            rows.append(row)

    if not rows:
        return []

    max_cols = max(len(r) for r in rows)
    header = rows[0] + [""] * (max_cols - len(rows[0]))
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(["---"] * max_cols) + "|"]
    for row in rows[1:]:
        row = row + [""] * (max_cols - len(row))
        lines.append("| " + " | ".join(row) + " |")
    return ["\n".join(lines)]


def has_block_children(node: Tag) -> bool:
    _INLINE_TAGS = {
        "a", "abbr", "b", "code", "em", "i", "img", "span",
        "strong", "br", "sup", "sub", "small", "u",
    }
    for c in node.descendants:
        if isinstance(c, Tag) and c.name.lower() not in _INLINE_TAGS:
            return True
    return False


def render_block(
    node,
    base_url: str = "",
    active_link: str = "",
    fc_style: bool = False,
) -> list[str]:
    """Recursively convert an HTML node tree to a list of markdown block strings."""
    out: list[str] = []

    if isinstance(node, NavigableString):
        text = re.sub(r"\s+", " ", str(node)).strip()
        if text and not is_garbage_text(text):
            if active_link and "](" not in text:
                out.append(f"[{text}]({active_link})")
            else:
                out.append(text)
        return out

    if not isinstance(node, Tag):
        return out

    name = node.name.lower()

    # Capture URL when at a block-level anchor (firecrawl style)
    current_link = active_link
    if fc_style and name == "a":
        href = resolve_url(node.get("href", "") or node.get("data-href", ""), base_url)
        if href:
            current_link = href

    if name == "pre":
        lang = node.get("data-language", "") or ""
        code_text = node.get_text().rstrip()
        if code_text.strip():
            out.append(f"```{lang}\n{code_text}\n```")
        return out

    if name == "table":
        out.extend(render_table(node, base_url))
        return out

    if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
        text = "".join(render_inline(c, base_url) for c in node.children).strip()
        if text:
            if current_link and "](" not in text:
                out.append(f"{'#' * int(name[1])} [{text}]({current_link})")
            else:
                out.append(f"{'#' * int(name[1])} {text}")
        return out

    if name in ("ul", "ol"):
        items = render_list(node, base_url, 0, current_link if fc_style else "")
        if items:
            out.append("\n".join(items))
        return out

    if name == "blockquote":
        inner_lines: list[str] = []
        for child in node.children:
            inner_lines.extend(render_block(child, base_url, current_link, fc_style))
        if inner_lines:
            quoted = "\n".join(f"> {line}" if line.strip() else ">" for line in inner_lines)
            out.append(quoted)
        return out

    if not has_block_children(node):
        text = render_inline(node, base_url).strip()
        if text and not is_garbage_text(text):
            if current_link and name != "a" and "](" not in text:
                out.append(f"[{text}]({current_link})")
            else:
                out.append(text)
        return out

    for child in node.children:
        out.extend(render_block(child, base_url, current_link, fc_style))

    return out


def html_to_markdown(main_node: Tag, base_url: str = "", fc_style: bool = False) -> str:
    """Convert a BeautifulSoup node to a deduplicated markdown string."""
    raw_blocks = render_block(main_node, base_url, fc_style=fc_style)
    md_blocks: list[str] = []

    for b in raw_blocks:
        b = b.strip()
        if not b:
            continue
        if b.startswith("```") or b.startswith("| "):
            md_blocks.append(b)
            continue
        if md_blocks and md_blocks[-1] == b:
            continue
        if len(b) > 30 and b in md_blocks[-15:]:
            continue
        md_blocks.append(b)

    final_text = "\n\n".join(md_blocks)
    return re.sub(r"\n{3,}", "\n\n", final_text).strip()


# ---------------------------------------------------------------------------
# Main content selection
# ---------------------------------------------------------------------------

def choose_main_node(soup: BeautifulSoup, prefer_main_content: bool) -> Tag:
    """Return the best content node: <main>/<article> or full <body>."""
    if not soup.body:
        return soup

    if not prefer_main_content:
        return soup.body

    candidates: list[Tag] = []
    for selector in ("main", "article", "[role='main']"):
        candidates.extend(soup.select(selector))

    if not candidates:
        return soup.body

    def score(tag: Tag) -> int:
        text_len = len(tag.get_text(" ", strip=True))
        heading_count = len(tag.find_all(["h1", "h2", "h3"]))
        list_count = len(tag.find_all(["ul", "ol"]))
        table_count = len(tag.find_all("table"))
        code_count = len(tag.find_all("pre"))
        return text_len + heading_count * 500 + list_count * 200 + table_count * 300 + code_count * 400

    best = max(candidates, key=score)
    return best if score(best) >= 500 else soup.body


def extract_footer_content(
    soup: BeautifulSoup,
    main_node: Tag,
    base_url: str,
    fc_style: bool = False,
) -> str:
    """Append footer content that lives outside the main content node."""
    sections: list[str] = []
    for footer in soup.find_all("footer"):
        if not is_outside_main(footer, main_node):
            continue
        clean_tree(soup, footer)
        md = html_to_markdown(footer, base_url=base_url, fc_style=fc_style)
        if md.strip():
            sections.append(md.strip())
    return ("\n\n---\n\n" + "\n\n".join(sections)) if sections else ""


# ---------------------------------------------------------------------------
# Top-level conversion
# ---------------------------------------------------------------------------

def parse_html_to_markdown(html: str, url: str, cfg: ScraperConfig) -> str:
    """
    Convert a raw HTML string to a YAML-front-matter markdown document.

    Parameters
    ----------
    html:
        Fully-rendered HTML from Playwright.
    url:
        Original URL (used for metadata and relative-URL resolution).
    cfg:
        Scraper configuration (controls content selection and link style).

    Returns
    -------
    str
        Markdown string with YAML front-matter header.
    """
    soup = BeautifulSoup(html, "html.parser")
    meta = get_metadata(soup, url)

    main_node = choose_main_node(soup, cfg.prefer_main_content)
    clean_tree(soup, main_node)
    body_md = html_to_markdown(main_node, base_url=url, fc_style=cfg.firecrawl_style)
    footer_md = extract_footer_content(soup, main_node, url, fc_style=cfg.firecrawl_style)

    safe_title = meta["title"].replace('"', '\\"')
    safe_desc = meta["description"].replace('"', '\\"')
    canonical = meta["canonical"].replace('"', '\\"') if meta["canonical"] else ""

    front_matter = [
        "---",
        f'title: "{safe_title}"',
        f'description: "{safe_desc}"',
        f"source_url: {meta['url']}",
        f"scraped_at: {meta['scraped_at']}",
    ]
    if canonical:
        front_matter.append(f'canonical_url: "{canonical}"')
    front_matter.append("---")

    body = body_md or "No extractable content found."
    return "\n".join(front_matter) + "\n\n" + body + (footer_md or "") + "\n"
