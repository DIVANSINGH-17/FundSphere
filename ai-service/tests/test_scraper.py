"""Grant link discovery on seed pages (no network, no Firecrawl).

ICSSR's pages carry an email disguised as a link ("https://cc [at] icssr
[dot] org"), which urllib can't parse; it used to end the crawl and drop
every grant link already found.

Discovery also recognises calls named "Scheme", "Programme" or "Fund",
follows a listing's next pages, and renders pages built by JavaScript
through Firecrawl (mocked here).
"""
from __future__ import annotations

import unittest
from unittest import mock

from scraper import firecrawl_scraper
from scraper.firecrawl_scraper import _join_link, crawl_for_grants
from scraper.smart_scheduler import _clean_candidate_url

_no_delay = mock.patch.object(firecrawl_scraper, "DISCOVERY_DELAY_SECONDS", 0)


def setUpModule():
    _no_delay.start()


def tearDownModule():
    _no_delay.stop()


def crawl(pages: dict[str, str], seed: str, rendered: dict[str, str] | None = None, **kwargs):
    """crawl_for_grants over fake pages; returns (links found, render calls, stats)."""
    render_calls: list[str] = []

    def render(url):
        render_calls.append(url)
        return (rendered or {}).get(url)

    stats: dict = {}
    with mock.patch.object(firecrawl_scraper, "_fetch_html", side_effect=lambda url, *a, **k: pages.get(url)), \
            mock.patch.object(firecrawl_scraper, "_render_html_with_firecrawl", side_effect=render), \
            mock.patch.object(firecrawl_scraper, "DISCOVERY_RENDER", True):
        found = crawl_for_grants(seed, stats=stats, **{"max_required": 8, **kwargs})
    return found, render_calls, stats

SEED = "https://icssr.org/"

PAGES = {
    SEED: """
        <a href="/senior-fellowship">Senior Fellowships</a>
        <a href="https://cc [at] icssr [dot] org">cc [at] icssr [dot] org</a>
        <a href="/doctoral-fellowship">Doctoral Fellowships</a>
    """,
}


class JoinLinkTests(unittest.TestCase):
    def test_disguised_email_is_skipped(self):
        self.assertIsNone(_join_link(SEED, "https://cc [at] icssr [dot] org"))

    def test_relative_link_is_made_absolute(self):
        self.assertEqual(_join_link(SEED, " /national-fellowship "), "https://icssr.org/national-fellowship")
