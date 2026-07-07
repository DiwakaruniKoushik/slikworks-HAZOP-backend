# tests/integration/test_semantic_matching_routes.py
"""
Route-level tests for semantic_matching.py — bulk_match (the complex one).
Simpler endpoints (match-hazards, confidence, precompute) are in a follow-up file.

Full FastAPI stack via `client` (Docker + testcontainer). get_semantic_service
is stubbed with a fake so no model/torch loads; webhook stubbed to no-op.

FLAGGED (test 3): bulk_match reads override.override_type, but HazardMappingInDB
has no override_type field (written by bulk_upsert, dropped on read-back via
Pydantic extra=ignore). Accessing it likely raises AttributeError -> 500, meaning
manual overrides in bulk_match are broken. xfail(strict=False) documents it.
"""

import numpy as np
import pytest
import pytest_asyncio

from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository, HazardRepository
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate

PROJECT = "proj1"
STUDY = "study1"
USER = "user@example.com"


class _FakeSemanticService:
    def __init__(self):
        self.batch_llm_calls = []
        self.embeddings_cache = {}

    async def get_or_compute_embedding(self, text, entity_type, entity_id, description=""):
        return np.zeros(8, dtype=float)

    async def match_hazards_batch_llm(self, combos, hazards, top_k=5, batch_size=25):
        self.batch_llm_calls.append(list(combos))
        if not combos or not hazards:
            return {}
        out = {}
        for c in combos:
            key = f"{c['function_id']}|{c['guideword_id']}"
            out[key] = [{**hazards[0], "similarity_score": 0.9,
                         "source": "llm_matching", "reason": "stubbed"}]
        return out

    async def compute_function_guideword_embedding(self, *a, **k):
        return np.zeros(8, dtype=float)


@pytest.fixture
def fake_service(monkeypatch):
    import app.api.v1.semantic_matching as sm
    svc = _FakeSemanticService()

    async def _get(db):
        return svc
    monkeypatch.setattr(sm, "get_semantic_service", _get)

    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(sm, "trigger_hazop_update_webhook", _noop)
    return svc


async def _seed_fgh(test_db):
    func = await FunctionRepository(test_db).create(
        FunctionCreate(function_id="F001", name="Braking"), "manual", USER, PROJECT, STUDY)
    gw = await GuidewordRepository(test_db).create(
        GuidewordCreate(guideword_id="GW001", name="No"), "manual", USER, PROJECT, STUDY)
    hz = await HazardRepository(test_db).create(
        HazardCreate(hazard_id="H001", name="Loss of braking"), "manual", USER, PROJECT, STUDY)
    return func, gw, hz


class TestBulkMatch:
    async def test_bulk_match_persists_and_returns(self, client, test_db, fake_service):
        func, gw, hz = await _seed_fgh(test_db)
        body = {
            "hazop_study_id": STUDY, "project_id": PROJECT, "created_by": USER,
            "combos": [{"functionId": str(func.id), "guidewordId": str(gw.id)}],
            "use_llm": True, "inbuilt_hazards": [],
        }
        r = await client.post("/api/v1/semantic-matching/bulk-match", json=body)
        assert r.status_code == 200
        data = r.json()
        assert data["success"] is True
        assert data["saved_count"] >= 1

        results = data["results"]
        assert len(results) == 1
        assert results[0]["method"] == "llm_matching"
        assert results[0]["matches"][0]["hazard_id"] == "H001"

        # persisted (function_id stored as the combo's mongo-id, so match on study)
        m = await test_db.hazard_mappings.find_one({"hazop_study_id": STUDY})
        assert m is not None
        assert "H001" in m["hazard_ids"]

    async def test_bulk_match_no_hazards_returns_empty(self, client, test_db, fake_service):
        # func + gw but NO hazards and no inbuilt -> early return, LLM never called
        func = await FunctionRepository(test_db).create(
            FunctionCreate(function_id="F001", name="Braking"), "manual", USER, PROJECT, STUDY)
        gw = await GuidewordRepository(test_db).create(
            GuidewordCreate(guideword_id="GW001", name="No"), "manual", USER, PROJECT, STUDY)
        body = {
            "hazop_study_id": STUDY, "project_id": PROJECT, "created_by": USER,
            "combos": [{"functionId": str(func.id), "guidewordId": str(gw.id)}],
            "use_llm": True, "inbuilt_hazards": [],
        }
        r = await client.post("/api/v1/semantic-matching/bulk-match", json=body)
        assert r.status_code == 200
        data = r.json()
        assert data["saved_count"] == 0
        assert data["results"] == []
        assert fake_service.batch_llm_calls == []   # LLM not invoked

    @pytest.mark.xfail(
        strict=False,
        reason="POSSIBLE BUG #5: bulk_match reads override.override_type, but "
               "HazardMappingInDB has no override_type field (bulk_upsert writes it to "
               "Mongo, but read-back via HazardMappingInDB drops it — Pydantic v2 "
               "extra=ignore). Accessing o.override_type likely raises AttributeError "
               "-> 500, meaning manual overrides in bulk_match don't skip AII and the "
               "endpoint errors when a matching override exists. strict=False: passes "
               "if override_type is somehow readable, xfails (documenting the 500) if "
               "not. Fix: add override_type to HazardMappingInDB or read it from the raw doc.",
    )
    async def test_manual_override_skips_ai(self, client, test_db, fake_service):
        func, gw, hz = await _seed_fgh(test_db)
        # Seed a MANUAL override for this function+guideword (human ids)
        await HazardMappingRepository(test_db).bulk_upsert(STUDY, PROJECT, USER, [{
            "function_id": "F001", "guideword_id": "GW001",
            "hazard_ids": ["H001"],
            "hazard_metadata": {"H001": {"hazardId": "H001", "overrideType": "manual"}},
            "override_type": "manual", "notes": None,
        }])
        body = {
            "hazop_study_id": STUDY, "project_id": PROJECT, "created_by": USER,
            "combos": [{"functionId": str(func.id), "guidewordId": str(gw.id)}],
            "use_llm": True, "inbuilt_hazards": [],
        }
        r = await client.post("/api/v1/semantic-matching/bulk-match", json=body)
        assert r.status_code == 200
        data = r.json()
        assert data["results"][0]["method"] == "manual_override"