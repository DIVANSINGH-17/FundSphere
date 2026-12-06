"""Tests for progress-report drafts (Objective 4, item 4.4): the entries, the
unsupported-claim check, and how a draft is put together.

Run from ai-service/:  python -m unittest discover -s tests -v
No API keys needed: the LLM call is replaced with a canned answer.
"""
from __future__ import annotations

import asyncio
import unittest
from decimal import Decimal
from unittest import mock

from award import report_writer
from award.claim_check import check_sentence, extract_facts, is_placeholder
from award.report_entries import build_entries, format_date, format_inr, indian_grouping
from award.report_writer import recheck, write_draft
from award.schemas import CheckDraftRequest, ReportInput

REPORT = dict(
    title="Annual progress report, year 1",
    period_start="2026-08-15",
    period_end="2027-08-14",
    grant=dict(project_title="Low-cost sensors for groundwater arsenic", agency="ANRF", scheme="Core Research Grant",
               sanction_no="ANRF/CRG/2026/000123", sanction_date="2026-07-30", start_date="2026-08-15",
               end_date="2029-08-14", total_sanctioned=3927000),
    objectives=["To develop a paper-strip sensor for arsenic in groundwater",
                "To validate the sensor in 20 villages of Ballia district"],
    outputs=[
        dict(id=12, type="PAPER", title="Paper-strip sensing of arsenic in groundwater", details="Analyst",
             date="2027-06", reference="10.1039/D7AN00123A"),
        dict(id=3, type="STUDENT", title="Ravi Kumar", details="JRF, joined Sep 2026", date="2026-09-01"),
        dict(id=4, type="STUDENT", title="Anjali Verma", details="M.Tech thesis submitted", date="2027-05"),
        dict(id=5, type="EQUIPMENT", title="Portable XRF analyser", details="Installed and working in the Water Lab",
             date="2027-01-20", amount=847000),
        dict(id=7, type="MILESTONE", title="Prototype tested in 5 villages",
             details="Arsenic above 10 ppb in 23 of 60 wells", date="2027-04"),
    ],
    budget=[dict(head="EQUIPMENT", allocated=1200000), dict(head="MANPOWER", allocated=1440000)],
    notes="Field trials in Ballia were delayed by 2 months by the monsoon.",
)


def report(**changes) -> ReportInput:
    return ReportInput(**{**REPORT, **changes})


ENTRIES = build_entries(report())


def problems(text, *sources):
    return check_sentence(text, list(sources), ENTRIES)


class FormattingTest(unittest.TestCase):
    def test_amounts_dates_and_grouping(self):
        self.assertEqual(format_inr(50_000), "₹50,000")
        self.assertEqual(format_inr(850_000), "₹8.5 lakh")
        self.assertEqual(format_inr(3_927_000), "₹39.27 lakh")
        self.assertEqual(format_inr(25_000_000), "₹2.5 crore")
        self.assertEqual(indian_grouping(3_927_000), "39,27,000")
        self.assertEqual(indian_grouping(999), "999")
        self.assertEqual(format_date("2027"), "2027")
        self.assertEqual(format_date("2027-03"), "March 2027")
        self.assertEqual(format_date("2027-03-04"), "4 March 2027")
