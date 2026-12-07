"""Tests for the checklist extractor's non-LLM parts.

Run from ai-service/:  python -m unittest discover -s tests -v
No API keys needed: the LLM call is replaced with a canned response.
"""
from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from proposal import analysis_cache
from proposal.pdf_extractor import extract_pages
from workspace import extractor, qa
from workspace.quote_check import QuoteLocator, locate_quote, normalise
from workspace.source_fetch import SourceFetchError, _check_public_host, _find_guidelines_pdf

PAGES = [
    "ANRF Core Research Grant\nGuidelines for applicants 2026-27",
    "",
    (
        "3. Documents to be submitted\n"
        "The proposal must be forwarded through the Head of the Institution with an\n"
        "endorsement certificate in the prescribed format (Annexure-II).\n"
        "Biodata of the PI not exceeding two pages should be attached."
    ),
    (
        "5. Budget\nOverhead charges shall be 10% of the total project cost,\n"
        "subject to a maximum of Rs. 5.0 lakh. The last date for online submission is 15 November 2026."
    ),
]


def make_pdf(page_texts: list[str]) -> bytes:
    """Build a minimal text PDF (one line per page) without extra libraries."""
    objects: list[bytes] = []
    kids = []
    font_id = 3 + 2 * len(page_texts)
    for i, text in enumerate(page_texts):
        page_id, content_id = 3 + 2 * i, 4 + 2 * i
        kids.append(f"{page_id} 0 R")
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode() if text else b""
        objects.append(
            f"{page_id} 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {content_id} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >> endobj\n".encode()
        )
        objects.append(
            f"{content_id} 0 obj << /Length {len(stream)} >> stream\n".encode() + stream + b"\nendstream endobj\n"
        )
    head = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        f"2 0 obj << /Type /Pages /Kids [{' '.join(kids)}] /Count {len(page_texts)} >> endobj\n".encode(),
    ]
    tail = [f"{font_id} 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n".encode()]
    body = b"%PDF-1.4\n"
    offsets = []
    for obj in head + objects + tail:
        offsets.append(len(body))
        body += obj
    xref = f"xref\n0 {len(offsets) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    trailer = f"trailer << /Size {len(offsets) + 1} /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF\n"
    return body + xref.encode() + trailer.encode()


class NormaliseTests(unittest.TestCase):
    def test_unifies_quotes_case_and_whitespace(self):
        self.assertEqual(normalise("The  PI’s   biodata\n(Annexure-II)."), "the pi s biodata annexure ii")

    def test_keeps_decimals_percent_and_rupee(self):
        self.assertEqual(normalise("10% of cost, max Rs. 5.0 lakh."), "10% of cost max rs 5.0 lakh")
