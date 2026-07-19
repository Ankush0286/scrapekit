"""
Unit tests for scrapekit.parser — no browser or network required.
"""

import pytest
from bs4 import BeautifulSoup

from scrapekit.config import ScraperConfig
from scrapekit.parser import (
    choose_main_node,
    clean_tree,
    get_metadata,
    html_to_markdown,
    is_garbage_text,
    parse_html_to_markdown,
    render_inline,
    resolve_url,
)


# ---------------------------------------------------------------------------
# resolve_url
# ---------------------------------------------------------------------------

class TestResolveUrl:
    def test_absolute_https(self):
        assert resolve_url("https://example.com/page", "https://base.com") == "https://example.com/page"

    def test_absolute_http(self):
        assert resolve_url("http://example.com", "https://base.com") == "http://example.com"

    def test_relative(self):
        assert resolve_url("/about", "https://example.com/") == "https://example.com/about"

    def test_javascript_scheme(self):
        assert resolve_url("javascript:void(0)", "https://example.com") == ""

    def test_mailto_scheme(self):
        assert resolve_url("mailto:foo@bar.com", "https://example.com") == ""

    def test_hash(self):
        assert resolve_url("#section", "https://example.com") == ""

    def test_empty(self):
        assert resolve_url("", "https://example.com") == ""


# ---------------------------------------------------------------------------
# is_garbage_text
# ---------------------------------------------------------------------------

class TestIsGarbageText:
    def test_empty_string(self):
        assert is_garbage_text("") is True

    def test_single_non_alnum(self):
        assert is_garbage_text("|") is True

    def test_normal_text(self):
        assert is_garbage_text("Hello world") is False

    def test_long_no_spaces(self):
        assert is_garbage_text("a" * 101) is True

    def test_json_noise(self):
        assert is_garbage_text("{{{{{}}}}}") is True


# ---------------------------------------------------------------------------
# render_inline
# ---------------------------------------------------------------------------

class TestRenderInline:
    def _parse(self, html: str):
        return BeautifulSoup(html, "html.parser")

    def test_strong(self):
        node = self._parse("<strong>bold</strong>").find("strong")
        assert render_inline(node) == "**bold**"

    def test_em(self):
        node = self._parse("<em>italic</em>").find("em")
        assert render_inline(node) == "*italic*"

    def test_code(self):
        node = self._parse("<code>x = 1</code>").find("code")
        assert render_inline(node) == "`x = 1`"

    def test_link(self):
        node = self._parse('<a href="https://example.com">click</a>').find("a")
        assert render_inline(node, "https://base.com") == "[click](https://example.com)"

    def test_img(self):
        node = self._parse('<img src="https://example.com/img.png" alt="logo">').find("img")
        assert render_inline(node, "https://base.com") == "![logo](https://example.com/img.png)"

    def test_br(self):
        node = self._parse("<br>").find("br")
        assert render_inline(node) == "  \n"


# ---------------------------------------------------------------------------
# html_to_markdown
# ---------------------------------------------------------------------------

class TestHtmlToMarkdown:
    def _node(self, html: str):
        return BeautifulSoup(html, "html.parser")

    def test_heading(self):
        node = self._node("<h1>Hello</h1>")
        md = html_to_markdown(node)
        assert md == "# Hello"

    def test_paragraph(self):
        node = self._node("<p>Simple paragraph.</p>")
        md = html_to_markdown(node)
        assert "Simple paragraph." in md

    def test_code_block(self):
        node = self._node('<pre data-language="python">x = 1</pre>')
        md = html_to_markdown(node)
        assert "```python" in md
        assert "x = 1" in md

    def test_unordered_list(self):
        node = self._node("<ul><li>Alpha</li><li>Beta</li></ul>")
        md = html_to_markdown(node)
        assert "- Alpha" in md
        assert "- Beta" in md

    def test_ordered_list(self):
        node = self._node("<ol><li>First</li><li>Second</li></ol>")
        md = html_to_markdown(node)
        assert "1. First" in md
        assert "2. Second" in md

    def test_table(self):
        html = "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>"
        node = self._node(html)
        md = html_to_markdown(node)
        assert "| A | B |" in md
        assert "| 1 | 2 |" in md

    def test_deduplication(self):
        # Same block repeated should only appear once
        html = "<p>Duplicate</p><p>Duplicate</p>"
        node = self._node(html)
        md = html_to_markdown(node)
        assert md.count("Duplicate") == 1

    def test_blockquote(self):
        node = self._node("<blockquote><p>Quoted text.</p></blockquote>")
        md = html_to_markdown(node)
        assert md.startswith(">")


# ---------------------------------------------------------------------------
# get_metadata
# ---------------------------------------------------------------------------

class TestGetMetadata:
    def test_title_extracted(self):
        soup = BeautifulSoup("<html><head><title>My Page</title></head></html>", "html.parser")
        meta = get_metadata(soup, "https://example.com")
        assert meta["title"] == "My Page"

    def test_description_extracted(self):
        html = '<html><head><meta name="description" content="Page desc"></head></html>'
        soup = BeautifulSoup(html, "html.parser")
        meta = get_metadata(soup, "https://example.com")
        assert meta["description"] == "Page desc"

    def test_fallback_title(self):
        soup = BeautifulSoup("<html></html>", "html.parser")
        meta = get_metadata(soup, "https://example.com/path")
        assert meta["title"] == "example.com"


# ---------------------------------------------------------------------------
# choose_main_node
# ---------------------------------------------------------------------------

class TestChooseMainNode:
    def test_prefers_main_tag(self):
        html = "<html><body><main><h1>Main</h1><p>Content here that is long enough.</p></main></body></html>"
        soup = BeautifulSoup(html, "html.parser")
        node = choose_main_node(soup, prefer_main_content=True)
        assert node.name == "main"

    def test_falls_back_to_body(self):
        html = "<html><body><p>Only body content.</p></body></html>"
        soup = BeautifulSoup(html, "html.parser")
        node = choose_main_node(soup, prefer_main_content=True)
        assert node.name == "body"

    def test_no_prefer_main(self):
        html = "<html><body><main><p>Content</p></main></body></html>"
        soup = BeautifulSoup(html, "html.parser")
        node = choose_main_node(soup, prefer_main_content=False)
        assert node.name == "body"


# ---------------------------------------------------------------------------
# parse_html_to_markdown (integration)
# ---------------------------------------------------------------------------

class TestParseHtmlToMarkdown:
    def test_front_matter_present(self):
        html = '<html><head><title>Test</title></head><body><p>Hello</p></body></html>'
        cfg = ScraperConfig()
        md = parse_html_to_markdown(html, "https://example.com", cfg)
        assert md.startswith("---")
        assert 'title: "Test"' in md
        assert "source_url: https://example.com" in md

    def test_content_present(self):
        html = '<html><head><title>T</title></head><body><p>My content</p></body></html>'
        cfg = ScraperConfig()
        md = parse_html_to_markdown(html, "https://example.com", cfg)
        assert "My content" in md

    def test_scripts_stripped(self):
        html = '<html><body><p>Keep</p><script>alert("drop")</script></body></html>'
        cfg = ScraperConfig()
        md = parse_html_to_markdown(html, "https://example.com", cfg)
        assert 'alert("drop")' not in md
        assert "Keep" in md
