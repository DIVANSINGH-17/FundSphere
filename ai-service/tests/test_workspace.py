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


class QuoteLocatorTests(unittest.TestCase):
    def test_exact_quote_on_cited_page(self):
        self.assertEqual(
            locate_quote("Biodata of the PI not exceeding two pages should be attached.", PAGES, 3),
            (True, 3),
        )

    def test_quote_split_across_pdf_lines(self):
        quote = "forwarded through the Head of the Institution with an endorsement certificate in the prescribed format"
        self.assertEqual(locate_quote(quote, PAGES, 3), (True, 3))

    def test_wrong_page_is_corrected(self):
        quote = "Overhead charges shall be 10% of the total project cost"
        self.assertEqual(locate_quote(quote, PAGES, 1), (True, 4))

    def test_small_extraction_noise_still_matches(self):
        # "Institute" instead of "Institution": 13 of 14 words match (0.93 >= 0.9).
        accepted = "The proposal must be forwarded through the Head of the Institute with an endorsement certificate"
        self.assertEqual(locate_quote(accepted, PAGES, 3), (True, 3))

    def test_paraphrase_is_not_verified(self):
        quote = "Applicants should attach a two page CV and get the HoI to sign the endorsement"
        self.assertEqual(locate_quote(quote, PAGES, 3), (False, 3))

    def test_invented_quote_is_not_verified(self):
        quote = "A plagiarism undertaking signed by all investigators is mandatory for this call"
        self.assertEqual(locate_quote(quote, PAGES, 2), (False, 2))

    def test_scattered_common_words_do_not_match(self):
        page = " ".join(["the of the and to of a in the for is"] * 40)
        quote = "the PI of the project and the head of the institution is to sign"
        self.assertEqual(locate_quote(quote, [page], 1), (False, 1))

    def test_short_quote_needs_exact_match(self):
        self.assertEqual(locate_quote("Annexure-II", PAGES, None), (True, 3))
        self.assertEqual(locate_quote("Annexure-IV", PAGES, None), (False, None))

    def test_empty_quote(self):
        self.assertEqual(QuoteLocator(PAGES).locate("", 2), (False, 2))


class CleanItemsTests(unittest.TestCase):
    def test_cleans_and_verifies_llm_output(self):
        raw = {
            "items": [
                {"category": "budget", "text": "Overhead max 10%, capped at Rs 5 lakh", "mandatory": True,
                 "source_quote": "Overhead charges shall be 10% of the total project cost,", "source_page": 3},
                {"category": "Documents", "text": "HoI endorsement (Annexure-II)", "needs_signoff": "true",
                 "source_quote": "endorsement certificate in the prescribed format (Annexure-II).", "source_page": 3},
                {"category": "document", "text": "HoI endorsement (Annexure-II)",
                 "source_quote": "duplicate", "source_page": 3},
                {"category": "astrology", "text": "Unknown category is dropped"},
                {"category": "key_dates", "text": "Submit online by 15 Nov 2026", "date": "2026-11-15",
                 "source_quote": "The last date for online submission is 15 November 2026.", "source_page": "4"},
                {"category": "format", "text": "Invented requirement", "date": "15/11/2026",
                 "source_quote": "Use Times New Roman 12 pt with 1 inch margins on all sides", "source_page": 2},
                "not a dict",
            ]
        }
        items = extractor.clean_items(raw, PAGES, has_page_numbers=True)
        self.assertEqual([i.category for i in items], ["documents", "format", "budget", "key_dates"])

        endorsement, invented, overhead, deadline = items
        self.assertTrue(endorsement.needs_signoff)
        self.assertTrue(endorsement.source_verified)
        self.assertFalse(invented.source_verified)
        self.assertIsNone(invented.date)           # non-ISO date dropped
        self.assertEqual(overhead.source_page, 4)  # corrected from 3
        self.assertTrue(overhead.source_verified)
        self.assertEqual(deadline.date, "2026-11-15")
        self.assertEqual(deadline.source_page, 4)

    def test_web_sources_have_no_page_numbers(self):
        raw = {"items": [{"category": "budget", "text": "Overhead 10%", "source_page": 4,
                          "source_quote": "Overhead charges shall be 10% of the total project cost"}]}
        [item] = extractor.clean_items(raw, ["\n".join(PAGES)], has_page_numbers=False)
        self.assertIsNone(item.source_page)
        self.assertTrue(item.source_verified)

    def test_proposal_sections_are_format_items_not_documents(self):
        raw = {"items": [
            {"category": "documents", "text": "Prepare the 'Work plan' section with a year-wise timeline."},
            {"category": "documents", "text": "Include a References section"},
            {"category": "documents", "text": "Attach the HoI endorsement certificate (Annexure-II)"},
            {"category": "documents", "text": "Attach documents listed in section 5"},
        ]}

        items = extractor.clean_items(raw, PAGES, has_page_numbers=True)

        by_text = {i.text: i.category for i in items}
        self.assertEqual(by_text["Prepare the 'Work plan' section with a year-wise timeline."], "format")
        self.assertEqual(by_text["Include a References section"], "format")
        self.assertEqual(by_text["Attach the HoI endorsement certificate (Annexure-II)"], "documents")
        self.assertEqual(by_text["Attach documents listed in section 5"], "documents")

    def test_rejects_output_without_items(self):
        with self.assertRaises(ValueError):
            extractor.clean_items({"something": "else"}, PAGES, has_page_numbers=True)
