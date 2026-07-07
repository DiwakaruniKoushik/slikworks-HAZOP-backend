# tests/integration/test_matching_orchestration.py
"""
Integration tests for SemanticMatchingService orchestration + confidence +
batch-embedding methods (the Mongo-touching ones):
  • find_matching_hazards            — LLM-first, embedding fallback on failure/no-key
  • match_hazards_with_override_check — override-first, else delegate, error -> success:False
  • calculate_confidence_for_hazards — per-hazard similarity, skips missing ids
  • batch_compute_embeddings         — fills the cache for all study entities

Real Mongo (Docker) for repo fetches. MODEL never loads: object.__new__ skips
__init__, repos attached manually, _encode/_cosine_similarity faked.
"""

import numpy as np
import pytest
import pytest_asyncio

from app.services.semantic_matching_service import SemanticMatchingService
from app.services import semantic_matching_service as sms_module
from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository, HazardRepository
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate

pytestmark = pytest.mark.integration

STUDY = "study1"
PROJECT = "proj1"
USER = "user@example.com"


@pytest_asyncio.fixture
async def svc(test_db):
    s = object.__new__(SemanticMatchingService)
    s.db = test_db
    s.function_repo  = FunctionRepository(test_db)
    s.guideword_repo = GuidewordRepository(test_db)
    s.hazard_repo    = HazardRepository(test_db)
    s.embeddings_cache = {}

    async def _fake_encode(text):
        return np.ones(4, dtype=float)
    s._encode = _fake_encode

    async def _fake_cosine(query, matrix):
        return np.array(s._fake_scores, dtype=float)
    s._cosine_similarity = _fake_cosine
    s._fake_scores = []

    async def _fake_combined(*a, **k):
        return np.zeros(4, dtype=float)
    s.compute_function_guideword_embedding = _fake_combined

    async def _fake_get_emb(*a, **k):
        return np.zeros(4, dtype=float)
    s.get_or_compute_embedding = _fake_get_emb
    return s


async def _seed_fgh(test_db, hazard_ids=("H001",)):
    await FunctionRepository(test_db).create(
        FunctionCreate(function_id="F001", name="Braking"), "manual", USER, PROJECT, STUDY)
    await GuidewordRepository(test_db).create(
        GuidewordCreate(guideword_id="GW001", name="No"), "manual", USER, PROJECT, STUDY)
    repo = HazardRepository(test_db)
    for hid in hazard_ids:
        await repo.create(HazardCreate(hazard_id=hid, name=f"Hazard {hid}"), "manual", USER, PROJECT, STUDY)


# =============================================================================
# find_matching_hazards — LLM-first orchestration
# =============================================================================

class TestFindMatchingHazardsOrchestration:
    async def test_llm_success_returns_llm_matches(self, svc, test_db, monkeypatch):
        await _seed_fgh(test_db)
        monkeypatch.setattr(sms_module.settings, "ANTHROPIC_API_KEY", "key", raising=False)

        async def _llm_ok(**k):
            return ([{"hazard_id": "H001", "source": "llm_matching"}], True)
        svc.match_hazards_with_llm = _llm_ok
        # embedding fallback should NOT be called
        called = {"embed": False}
        async def _embed(*a, **k):
            called["embed"] = True
            return []
        svc.find_matching_hazards_embedding = _embed

        out = await svc.find_matching_hazards(STUDY, "F001", "GW001")
        assert out[0]["hazard_id"] == "H001"
        assert called["embed"] is False          # LLM succeeded -> no fallback

    async def test_llm_failure_falls_back_to_embedding(self, svc, test_db, monkeypatch):
        await _seed_fgh(test_db)
        monkeypatch.setattr(sms_module.settings, "ANTHROPIC_API_KEY", "key", raising=False)

        async def _llm_fail(**k):
            return ([], False)
        svc.match_hazards_with_llm = _llm_fail
        async def _embed(*a, **k):
            return [{"hazard_id": "H999", "source": "embedding"}]
        svc.find_matching_hazards_embedding = _embed

        out = await svc.find_matching_hazards(STUDY, "F001", "GW001")
        assert out[0]["source"] == "embedding"   # fell back

    async def test_no_api_key_uses_embedding(self, svc, test_db, monkeypatch):
        await _seed_fgh(test_db)
        monkeypatch.setattr(sms_module.settings, "ANTHROPIC_API_KEY", "", raising=False)
        called = {"llm": False}
        async def _llm(**k):
            called["llm"] = True
            return ([], True)
        svc.match_hazards_with_llm = _llm
        async def _embed(*a, **k):
            return [{"hazard_id": "H001", "source": "embedding"}]
        svc.find_matching_hazards_embedding = _embed

        out = await svc.find_matching_hazards(STUDY, "F001", "GW001")
        assert out[0]["source"] == "embedding"
        assert called["llm"] is False            # no key -> LLM never attempted

    async def test_missing_function_returns_empty(self, svc, test_db):
        # nothing seeded
        out = await svc.find_matching_hazards(STUDY, "F001", "GW001")
        assert out == []


# =============================================================================
# match_hazards_with_override_check
# =============================================================================

class TestOverrideCheck:
    @pytest.mark.xfail(
        strict=False,
        reason="BUG #5 (second call site): match_hazards_with_override_check reads "
               "override.override_type, but HazardMappingInDB has no override_type field "
               "(bulk_upsert writes it to Mongo; read-back drops it via Pydantic extra=ignore). "
               "The AttributeError is SWALLOWED by the method's try/except, so the manual "
               "override is SILENTLY IGNORED and matching re-runs — a user's manual hazard "
               "mapping is discarded with no error. Worse than the bulk_match manifestation "
               "(which 500s). Fix: add override_type to HazardMappingInDB (fixes both sites). "
               "strict=False: passes if override_type becomes readable, xfails documenting the "
               "silent-discard until then.",
    )
    async def test_override_present_short_circuits(self, svc, test_db):
        await _seed_fgh(test_db, ["H001"])
        # Seed a manual override for F001/GW001
        await HazardMappingRepository(test_db).bulk_upsert(STUDY, PROJECT, USER, [{
            "function_id": "F001", "guideword_id": "GW001", "hazard_ids": ["H001"],
            "hazard_metadata": {"H001": {"hazardId": "H001", "overrideType": "manual"}},
            "override_type": "manual", "notes": None,
        }])
        # matching should NOT be invoked
        called = {"match": False}
        async def _fmh(*a, **k):
            called["match"] = True
            return []
        svc.find_matching_hazards = _fmh

        result = await svc.match_hazards_with_override_check(STUDY, "F001", "GW001")
        assert result["method"] == "manual_override"
        assert result["total_matches"] == 1
        assert result["matches"][0]["hazard_id"] == "H001"
        assert called["match"] is False          # short-circuited

    async def test_no_override_delegates_to_matching(self, svc, test_db):
        await _seed_fgh(test_db, ["H001"])
        async def _fmh(*a, **k):
            return [{"hazard_id": "H001", "source": "llm_matching"}]
        svc.find_matching_hazards = _fmh

        result = await svc.match_hazards_with_override_check(STUDY, "F001", "GW001")
        assert result["success"] is True
        assert result["total_matches"] == 1

    async def test_matching_error_returns_success_false(self, svc, test_db):
        await _seed_fgh(test_db, ["H001"])
        async def _boom(*a, **k):
            raise RuntimeError("matching exploded")
        svc.find_matching_hazards = _boom

        result = await svc.match_hazards_with_override_check(STUDY, "F001", "GW001")
        assert result["success"] is False
        assert result["method"] == "error"
        assert "exploded" in result["error"]


# =============================================================================
# calculate_confidence_for_hazards
# =============================================================================

class TestCalculateConfidence:
    async def test_returns_score_per_hazard(self, svc, test_db):
        await _seed_fgh(test_db, ["H001", "H002"])
        svc._fake_scores = [0.9, 0.6]
        scores = await svc.calculate_confidence_for_hazards(STUDY, "F001", "GW001", ["H001", "H002"])
        assert scores == {"H001": pytest.approx(0.9), "H002": pytest.approx(0.6)}

    async def test_skips_missing_hazard_ids(self, svc, test_db):
        await _seed_fgh(test_db, ["H001"])
        svc._fake_scores = [0.9]   # only the one valid hazard contributes
        scores = await svc.calculate_confidence_for_hazards(STUDY, "F001", "GW001", ["H001", "H999"])
        assert set(scores.keys()) == {"H001"}     # H999 skipped

    async def test_missing_function_returns_empty(self, svc, test_db):
        out = await svc.calculate_confidence_for_hazards(STUDY, "F001", "GW001", ["H001"])
        assert out == {}


# =============================================================================
# batch_compute_embeddings
# =============================================================================

class TestBatchComputeEmbeddings:
    async def test_fills_cache_for_all_entities(self, svc, test_db):
        await _seed_fgh(test_db, ["H001", "H002"])
        # Use the REAL get_or_compute_embedding so the cache is populated
        # (the fixture faked it; restore the real bound method for this test).
        svc.get_or_compute_embedding = SemanticMatchingService.get_or_compute_embedding.__get__(svc)
        await svc.batch_compute_embeddings(STUDY)
        keys = set(svc.embeddings_cache.keys())
        assert "function:F001" in keys
        assert "guideword:GW001" in keys
        assert "hazard:H001" in keys and "hazard:H002" in keys