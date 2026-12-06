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


class EntriesTest(unittest.TestCase):
    def test_every_record_becomes_an_entry_with_a_stable_id(self):
        self.assertEqual(
            list(ENTRIES),
            ["grant", "period", "obj_1", "obj_2", "out_12", "out_3", "out_4", "out_5", "out_7",
             "budget_EQUIPMENT", "budget_MANPOWER", "budget_total", "note"])
        self.assertIn("Objective 2: To validate", ENTRIES["obj_2"].text)
        self.assertIn("45% of the budget heads' total", ENTRIES["budget_EQUIPMENT"].text)
        self.assertEqual(ENTRIES["out_5"].amounts, [847000])

    def test_no_note_and_no_budget_means_no_such_entries(self):
        entries = build_entries(report(notes="  ", budget=[]))
        self.assertNotIn("note", entries)
        self.assertNotIn("budget_total", entries)


class ExtractionTest(unittest.TestCase):
    def test_amounts_in_rupees_lakh_and_crore(self):
        facts = extract_facts("It cost ₹8.5 lakh, Rs. 12,00,000 and 1.2 crore; also INR 500.")
        self.assertEqual([a for a, _, _ in facts.amounts], [850000, 1200000, 500, 12000000])
        self.assertEqual(facts.numbers, [])

    def test_dates_at_the_precision_written(self):
        facts = extract_facts("From 15 August 2026, March 14, 2027, 01/02/2027, 2027-03-04, June 2027 and FY 2026-27.")
        self.assertEqual(sorted(d for d, _ in facts.dates),
                         ["2026", "2026-08-15", "2027", "2027-02-01", "2027-03-04", "2027-03-14", "2027-06"])
        self.assertEqual(facts.numbers, [])

    def test_ranges_that_share_a_year(self):
        facts = extract_facts("Flights stopped from June to August 2027 and from 1 to 15 March 2028.")
        self.assertEqual([d for d, _ in facts.dates], ["2027-06", "2027-08", "2028-03-01", "2028-03-15"])
        self.assertEqual(facts.numbers, [])
        # What the evaluation found: the note gives "June to August 2027", the AI writes "June 2027".
        entries = build_entries(report(notes="Drone flights were stopped from June to August 2027 because of the monsoon."))
        self.assertEqual(check_sentence("Drone flights were suspended from June 2027 to August 2027.", ["note"], entries), [])
        self.assertTrue(check_sentence("Drone flights were suspended from May 2027.", ["note"], entries))

    def test_numbers_percentages_words_quotes_and_names(self):
        facts = extract_facts('Dr. Meena Sharma tested "A new sensor" in twelve villages, 23% of 60 wells, in 2027.')
        self.assertEqual(facts.quotes, ["A new sensor"])
        self.assertEqual([n for n, _ in facts.numbers], [Decimal(23), Decimal(60), Decimal(12)])
        self.assertEqual([d for d, _ in facts.dates], ["2027"])
        self.assertEqual(facts.names, ["Meena", "Sharma"])

    def test_generic_report_words_are_not_names(self):
        facts = extract_facts("The JRF and the Principal Investigator met the Equipment head target under Objective 1.")
        self.assertEqual(facts.names, [])
        facts = extract_facts("A Junior Research Fellow joined the Department; the Indian Institute of Technology Kanpur helped.")
        self.assertEqual(facts.names, ["Technology", "Kanpur"])

    def test_placeholders(self):
        self.assertTrue(is_placeholder(" [Add the amount spent.] "))
        self.assertFalse(is_placeholder("The amount [add it] was spent."))


class SupportedSentencesTest(unittest.TestCase):
    def test_restating_an_entry(self):
        self.assertEqual(problems("Ravi Kumar joined the project as a JRF in September 2026.", "out_3"), [])
        self.assertEqual(problems('The paper "Paper-strip sensing of arsenic in groundwater" appeared in Analyst '
                                  "in June 2027.", "out_12"), [])
        self.assertEqual(problems("The prototype was tested in 5 villages, and arsenic above 10 ppb was found in "
                                  "23 of 60 wells.", "out_7"), [])
        self.assertEqual(problems("Field trials in Ballia were delayed by 2 months owing to the monsoon.", "note"), [])
        self.assertEqual(problems("This report covers 15 August 2026 to 14 August 2027.", "period"), [])

    def test_amounts_match_to_the_precision_written(self):
        self.assertEqual(problems("A portable XRF analyser costing ₹8.5 lakh was installed in January 2027.", "out_5"), [])
        self.assertEqual(problems("The analyser cost Rs. 8,47,000.", "out_5"), [])

    def test_counting_cited_entries(self):
        self.assertEqual(problems("2 students were trained.", "out_3", "out_4"), [])
        self.assertEqual(problems("The project produced 1 paper and trained 2 students.", "out_12", "out_3", "out_4"), [])

    def test_objective_numbers_and_years_from_cited_entries(self):
        self.assertEqual(problems("Under Objective 2, the prototype was tested in 5 villages.", "obj_2", "out_7"), [])
        self.assertEqual(problems("The work was done under sanction order ANRF/CRG/2026/000123.", "grant"), [])

    def test_a_sentence_without_facts_needs_no_source(self):
        self.assertEqual(problems("The work on the sensor continued during the period."), [])
