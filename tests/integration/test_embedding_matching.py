# tests/integration/test_embedding_matching.py
"""
Tests for SemanticMatchingService.find_matching_hazards_embedding — the
embedding-based ranking algorithm (absolute threshold, relative threshold,
top_k, sort order).

Real Mongo (Docker) for the repo fetches, but the MODEL is never loaded:
the service is built via object.__new__ (skips __init__), its repos are
attached manually, and _encode/_cosine_similarity/compute_function_guideword_
embedding are replaced with deterministic fakes. This isolates the ranking
math — the returned similarity scores are controlled, so each filter/sort
branch is asserted independently.
"""

import numpy as np
import pytest
import pytest_asyncio

from app.services.semantic_matching_service import SemanticMatchingService
from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository, HazardRepository
from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate

pytestmark = pytest.mark.integration

STUDY = "study1"
PROJECT = "proj1"
USER = "user@example.com"


@pytest_asyncio.fixture
async def svc(test_db):
    """A model-free service wired to the test db, with encode/similarity faked.
    __init__ is bypassed so the 1.3GB SentenceTransformer never loads."""
    s = object.__new__(SemanticMatchingService)
    s.db = test_db
    s.function_repo  = FunctionRepository(test_db)
    s.guideword_repo = GuidewordRepository(test_db)
    s.hazard_repo    = HazardRepository(test_db)
    s.embeddings_cache = {}

    # Fixed combined embedding (value irrelevant — similarity is faked below)
    async def _fake_combined(*a, **k):
        return np.zeros(4, dtype=float)
    s.compute_function_guideword_embedding = _fake_combined

    # get_or_compute_embedding just returns a placeholder per hazard
    async def _fake_get_emb(*a, **k):
        return np.zeros(4, dtype=float)
    s.get_or_compute_embedding = _fake_get_emb

    # _cosine_similarity returns whatever we stash in s._fake_scores, in
    # hazard order. Tests set s._fake_scores before calling.
    async def _fake_cosine(query, matrix):
        return np.array(s._fake_scores, dtype=float)
    s._cosine_similarity = _fake_cosine
    s._fake_scores = []

    return s


async def _seed(test_db, hazard_ids):
    await FunctionRepository(test_db).create(
        FunctionCreate(function_id="F001", name="Braking"), "manual", USER, PROJECT, STUDY)
    await GuidewordRepository(test_db).create(
        GuidewordCreate(guideword_id="GW001", name="No"), "manual", USER, PROJECT, STUDY)
    repo = HazardRepository(test_db)
    for hid in hazard_ids:
        await repo.create(HazardCreate(hazard_id=hid, name=f"Hazard {hid}"), "manual", USER, PROJECT, STUDY)


# =============================================================================
# EARLY RETURNS
# =============================================================================

class TestEarlyReturns:
    async def test_missing_function_returns_empty(self, svc, test_db):
        # Only a guideword + hazard seeded, no function
        await GuidewordRepository(test_db).create(
            GuidewordCreate(guideword_id="GW001", name="No"), "manual", USER, PROJECT, STUDY)
        out = await svc.find_matching_hazards_embedding(STUDY, "F001", "GW001")
        assert out == []

    async def test_no_hazards_returns_empty(self, svc, test_db):
        await FunctionRepository(test_db).create(
            FunctionCreate(function_id="F001", name="Braking"), "manual", USER, PROJECT, STUDY)
        await GuidewordRepository(test_db).create(
            GuidewordCreate(guideword_id="GW001", name="No"), "manual", USER, PROJECT, STUDY)
        out = await svc.find_matching_hazards_embedding(STUDY, "F001", "GW001")
        assert out == []


# =============================================================================
# ABSOLUTE THRESHOLD
# =============================================================================

class TestAbsoluteThreshold:
    async def test_drops_below_absolute(self, svc, test_db):
        await _seed(test_db, ["H001", "H002", "H003"])
        # scores in hazard (order) order: H001=0.9, H002=0.2, H003=0.5
        svc._fake_scores = [0.9, 0.2, 0.5]
        out = await svc.find_matching_hazards_embedding(
            STUDY, "F001", "GW001", absolute_threshold=0.3, use_relative_threshold=False,
        )
        ids = {m["hazard_id"] for m in out}
        assert ids == {"H001", "H003"}   # H002 (0.2 < 0.3) dropped

    async def test_all_below_absolute_returns_empty(self, svc, test_db):
        await _seed(test_db, ["H001", "H002"])
        svc._fake_scores = [0.1, 0.05]
        out = await svc.find_matching_hazards_embedding(
            STUDY, "F001", "GW001", absolute_threshold=0.3,
        )
        assert out == []


# =============================================================================
# SORT ORDER + top_k
# =============================================================================

class TestSortAndTopK:
    async def test_sorted_descending_by_score(self, svc, test_db):
        await _seed(test_db, ["H001", "H002", "H003"])
        svc._fake_scores = [0.4, 0.9, 0.6]   # H001=0.4, H002=0.9, H003=0.6
        out = await svc.find_matching_hazards_embedding(
            STUDY, "F001", "GW001", absolute_threshold=0.0, use_relative_threshold=False,
        )
        assert [m["hazard_id"] for m in out] == ["H002", "H003", "H001"]
        assert [m["similarity_score"] for m in out] == [0.9, 0.6, 0.4]

    async def test_top_k_truncates(self, svc, test_db):
        await _seed(test_db, ["H001", "H002", "H003", "H004"])
        svc._fake_scores = [0.9, 0.8, 0.7, 0.6]
        out = await svc.find_matching_hazards_embedding(
            STUDY, "F001", "GW001", top_k=2, absolute_threshold=0.0, use_relative_threshold=False,
        )
        assert len(out) == 2
        assert [m["hazard_id"] for m in out] == ["H001", "H002"]  # top 2 by score


# =============================================================================
# RELATIVE THRESHOLD
# =============================================================================

class TestRelativeThreshold:
    async def test_relative_cutoff_from_best(self, svc, test_db):
        await _seed(test_db, ["H001", "H002", "H003"])
        # best = 0.9; relative_threshold 0.2 -> keep >= 0.7
        svc._fake_scores = [0.9, 0.75, 0.5]   # H001=0.9, H002=0.75, H003=0.5
        out = await svc.find_matching_hazards_embedding(
            STUDY, "F001", "GW001",
            absolute_threshold=0.0, relative_threshold=0.2, use_relative_threshold=True,
        )
        ids = {m["hazard_id"] for m in out}
        assert ids == {"H001", "H002"}   # H003 (0.5 < 0.9-0.2) dropped by relative cutoff

    async def test_relative_disabled_keeps_all_above_absolute(self, svc, test_db):
        await _seed(test_db, ["H001", "H002", "H003"])
        svc._fake_scores = [0.9, 0.75, 0.5]
        out = await svc.find_matching_hazards_embedding(
            STUDY, "F001", "GW001",
            absolute_threshold=0.3, relative_threshold=0.2, use_relative_threshold=False,
        )
        ids = {m["hazard_id"] for m in out}
        assert ids == {"H001", "H002", "H003"}   # relative off -> only absolute applies


# =============================================================================
# RESULT SHAPE
# =============================================================================

class TestResultShape:
    async def test_match_carries_source_and_fields(self, svc, test_db):
        await _seed(test_db, ["H001"])
        svc._fake_scores = [0.9]
        out = await svc.find_matching_hazards_embedding(
            STUDY, "F001", "GW001", absolute_threshold=0.0, use_relative_threshold=False,
        )
        m = out[0]
        assert m["hazard_id"] == "H001"
        assert m["source"] == "embedding"
        assert m["similarity_score"] == 0.9
        assert "hazard_name" in m
