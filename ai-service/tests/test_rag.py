"""Tests for the RAG recommender pipeline, its scoring filters, and the eval
metrics. No API calls: Pinecone, CoreBackend and the LLM judge are faked."""
from __future__ import annotations

import json
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from eval import run as eval_run
from rag import recommender as recommender_module
from rag.cache import query_cache
from rag.config import settings
from rag.countries import UNRESOLVED_GROUP, canonical_country, country_allows, country_keys
from rag.document_builder import build_pinecone_records, chunk_text, estimate_tokens
from rag.filters import (
    eligibility_gaps,
    is_almost_eligible,
    APPLICANT_ALIASES,
    INSTITUTION_ALIASES,
    _match_strength,
    eligibility_score,
    funding_fit,
    is_strictly_disqualified,
    keyword_overlap_score,
)
from rag.pinecone_client import PineconeService
from rag.profile_builder import build_profile_only_text, build_user_query_text
from rag.recommender import RecommenderService, blend, candidate_signals, relevance_from_rerank
from rag.schemas import (
    GrantData,
    KeywordCandidate,
    RecommendationItem,
    RecommendationRequest,
    SemanticHit,
    UserProfile,
)
from rag.springboot_client import SpringBootClient

FUTURE = (datetime.now(timezone.utc) + timedelta(days=40)).date().isoformat()
PAST = (datetime.now(timezone.utc) - timedelta(days=10)).date().isoformat()

# Pinned for every pipeline test: no LLM calls, no cache, filters on.
PIPELINE_SETTINGS = {
    "enable_query_expansion": False,
    "enable_hyde": False,
    "enable_llm_judge": False,
    "enable_query_cache": False,
    "enable_profile_query_split": False,
    "enable_structured_rerank_prompt": False,
    "enable_segment_weights": False,
    "enable_batch_embeddings": True,
    "use_rerank": True,
    "use_keyword_channel": True,
    "use_soft_filters": True,
    "exclude_expired_grants": True,
    "enable_hard_eligibility_filter": True,
    "rrf_pool_size": 30,
    "rerank_top_k": 16,
}

PROFILE = UserProfile(
    country="India",
    applicantType="Researcher",
    hasPhd=False,
    citizenship="India",
    researchInterests=["Solar Energy"],
    keywords=["photovoltaics"],
)


def grant(gid: int, title: str, deadline: str = FUTURE, **extra) -> dict:
    return {
        "grant_id": gid,
        "grant_title": title,
        "chunk_text": f"{title} description",
        "application_deadline": deadline,
        **extra,
    }


class FakePinecone:
    """Returns `semantic` grants for every query (it does not apply filters,
    so the recommender's own filtering is what's under test) and reranks by
    the given scores. `store` holds extra grants only reachable by id."""

    def __init__(self, semantic, rerank_scores, store=()):
        self.semantic = list(semantic)
        self.store = {g["grant_id"]: g for g in [*self.semantic, *store]}
        self.rerank_scores = rerank_scores
        self.filters = []
        self.queries = []
        self.reranked_ids = []

    def batch_search(self, queries, top_k, metadata_filter=None, alpha=0.7):
        self.filters.append(metadata_filter)
        self.queries.extend(queries)
        hits = [
            SemanticHit(grantId=g["grant_id"], semanticScore=1.0 - i * 0.01, fields=dict(g))
            for i, g in enumerate(self.semantic)
        ]
        return [hits[:top_k] for _ in queries]

    def search(self, query_text, top_k, metadata_filter=None, alpha=0.7):
        return self.batch_search([query_text], top_k, metadata_filter, alpha)[0]

    def fetch_metadata_by_grant_ids(self, grant_ids):
        return {gid: dict(self.store[gid]) for gid in grant_ids if gid in self.store}

    def rerank(self, query, documents, top_n, text_field="text"):
        self.reranked_ids = [d["_grant_id"] for d in documents]
        ranked = sorted(documents, key=lambda d: self.rerank_scores.get(d["_grant_id"], 0.0), reverse=True)
        return [
            {**d, "_rerank_score": self.rerank_scores.get(d["_grant_id"], 0.0), "_rerank_rank": i}
            for i, d in enumerate(ranked[:top_n], start=1)
        ]
