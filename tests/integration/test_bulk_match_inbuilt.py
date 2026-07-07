# tests/integration/test_bulk_match_inbuilt.py
"""
Tests for the inbuilt-hazards path in bulk_match (semantic_matching.py ~64-105):
dedup (by exact name AND embedding similarity vs INBUILT_SIMILARITY_THRESHOLD),
matching inclusion, and _save_inbuilt_hazards id-remap.

This path runs only when request.inbuilt_hazards is non-empty — the existing
bulk_match test passed []. MODEL never loads: get_semantic_service is monkey-
patched to return an object.__new__ service with get_or_compute_embedding and
match_hazards_batch_llm faked. The dedup's cosine_similarity is the REAL sklearn
call operating on the controlled vectors we return, so similarity is
deterministic (orthogonal -> 0 survives; identical -> 1 deduped).
"""

import numpy as np
import pytest
import pytest_asyncio
from datetime import datetime

from app.services.semantic_matching_service import SemanticMatchingService
from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository, HazardRepository
from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate

pytestmark = pytest.mark.integration

PROJECT = "proj1"
STUDY = "study1"
USER = "user@example.com"


@pytest_asyncio.fixture
async def patched_service(test_db, monkeypatch):
    """A model-free service returned by a patched get_semantic_service.
    Tests set .llm_return (the batch-LLM dict) and .emb_map (name->vector)
    to drive matching selection and dedup similarity."""
    s = object.__new__(SemanticMatchingService)
    s.db = test_db
    s.function_repo  = FunctionRepository(test_db)
    s.guideword_repo = GuidewordRepository(test_db)
    s.hazard_repo    = HazardRepository(test_db)
    s.embeddings_cache = {}
    s.emb_map = {}          # hazard name -> np.array, controls dedup similarity
    s.llm_return = {}       # what match_hazards_batch_llm returns

    async def _fake_get_emb(text, entity_type, entity_id, description=""):
        # Return the controlled vector for this hazard name; default orthogonal-ish
        return s.emb_map.get(text, np.array([0.0, 0.0, 0.0, 1.0]))
    s.get_or_compute_embedding = _fake_get_emb

    async def _fake_batch_llm(combos, hazards, top_k=5, batch_size=25):
        return s.llm_return
    s.match_hazards_batch_llm = _fake_batch_llm

    async def _fake_combined(*a, **k):
        return np.zeros(4)
    s.compute_function_guideword_embedding = _fake_combined

    async def _get_svc(db):
        s.set_db(db) if hasattr(s, "set_db") else None
        return s
    # Patch the singleton getter the route imports
    import app.api.v1.semantic_matching as sm
    monkeypatch.setattr(sm, "get_semantic_service", _get_svc)
    # Silence the webhook
    async def _noop(**k):
        return None
    monkeypatch.setattr(sm, "trigger_hazop_update_webhook", _noop)
    return s


async def _seed_fg(test_db):
    await FunctionRepository(test_db).create(
        FunctionCreate(function_id="F001", name="Braking"), "manual", USER, PROJECT, STUDY)
    await GuidewordRepository(test_db).create(
        GuidewordCreate(guideword_id="GW001", name="No"), "manual", USER, PROJECT, STUDY)


async def _seed_hazard(test_db, hid, name, description=""):
    await HazardRepository(test_db).create(
        HazardCreate(hazard_id=hid, name=name, description=description),
        "manual", USER, PROJECT, STUDY)


def _body(inbuilt, function_id="F001", guideword_id="GW001"):
    return {
        "hazop_study_id": STUDY, "project_id": PROJECT, "created_by": USER,
        "combos": [{"functionId": function_id, "guidewordId": guideword_id}],
        "use_llm": True, "inbuilt_hazards": inbuilt,
    }


# =============================================================================
# INBUILT HAZARD SAVED when dissimilar + selected by matching
# =============================================================================

class TestInbuiltSaved:
    async def test_dissimilar_selected_inbuilt_is_saved(self, client, test_db, patched_service):
        await _seed_fg(test_db)
        await _seed_hazard(test_db, "H001", "Existing Fire")

        # Existing hazard vector vs inbuilt vector: orthogonal -> similarity 0 -> survives dedup
        patched_service.emb_map = {
            "Existing Fire": np.array([1.0, 0.0, 0.0, 0.0]),
            "Novel Hazard":  np.array([0.0, 1.0, 0.0, 0.0]),
        }
        # Need the combo's mongo-id key for func/gw. Fetch them:
        func = await test_db.hazop_functions.find_one({"function_id": "F001"})
        gw   = await test_db.hazop_guidewords.find_one({"guideword_id": "GW001"})

        # LLM matches the inbuilt hazard (by its ORIGINAL inbuilt id) for this combo.
        # Route key is f"{function_id}|{guideword_id}" (human ids).
        patched_service.llm_return = {
            "F001|GW001": [{"hazard_id": "IB-1", "similarity_score": 0.9, "reason": "match"}]
        }

        body = _body([{"hazard_id": "IB-1", "name": "Novel Hazard", "description": "new"}])
        # combos must key by mongo id (bulk_match maps func_map by str(f.id))
        body["combos"] = [{"functionId": str(func["_id"]), "guidewordId": str(gw["_id"])}]

        r = await client.post("/api/v1/semantic-matching/bulk-match", json=body)
        assert r.status_code == 200
        data = r.json()
        assert data["inbuilt_added"] == 1

        # A new hazard was created in the study (id remapped to H###)
        hazards = await test_db.hazop_hazards.find({"hazop_study_id": STUDY}).to_list(None)
        names = {h["name"] for h in hazards}
        assert "Novel Hazard" in names


# =============================================================================
# DEDUP by exact name
# =============================================================================

class TestDedupByName:
    async def test_exact_name_match_not_added(self, client, test_db, patched_service):
        await _seed_fg(test_db)
        await _seed_hazard(test_db, "H001", "Loss of Control")
        func = await test_db.hazop_functions.find_one({"function_id": "F001"})
        gw   = await test_db.hazop_guidewords.find_one({"guideword_id": "GW001"})

        patched_service.emb_map = {
            "Loss of Control": np.array([1.0, 0.0, 0.0, 0.0]),
        }
        patched_service.llm_return = {"F001|GW001": []}

        # Inbuilt has the SAME name as existing -> deduped by name before embedding check
        body = _body([{"hazard_id": "IB-1", "name": "Loss of Control", "description": ""}])
        body["combos"] = [{"functionId": str(func["_id"]), "guidewordId": str(gw["_id"])}]

        r = await client.post("/api/v1/semantic-matching/bulk-match", json=body)
        assert r.status_code == 200
        assert r.json()["inbuilt_added"] == 0

        hazards = await test_db.hazop_hazards.find({"hazop_study_id": STUDY}).to_list(None)
        assert len(hazards) == 1   # only the original


# =============================================================================
# DEDUP by embedding similarity
# =============================================================================

class TestDedupBySimilarity:
    async def test_high_similarity_not_added(self, client, test_db, patched_service):
        await _seed_fg(test_db)
        await _seed_hazard(test_db, "H001", "Existing Hazard")
        func = await test_db.hazop_functions.find_one({"function_id": "F001"})
        gw   = await test_db.hazop_guidewords.find_one({"guideword_id": "GW001"})

        # Different NAME (passes name dedup) but IDENTICAL vector -> similarity 1.0 >= 0.85 -> deduped
        shared_vec = np.array([1.0, 0.0, 0.0, 0.0])
        patched_service.emb_map = {
            "Existing Hazard": shared_vec,
            "Renamed Duplicate": shared_vec,
        }
        patched_service.llm_return = {"F001|GW001": []}

        body = _body([{"hazard_id": "IB-1", "name": "Renamed Duplicate", "description": ""}])
        body["combos"] = [{"functionId": str(func["_id"]), "guidewordId": str(gw["_id"])}]

        r = await client.post("/api/v1/semantic-matching/bulk-match", json=body)
        assert r.status_code == 200
        assert r.json()["inbuilt_added"] == 0   # embedding-deduped despite different name


# =============================================================================
# SURVIVES dedup but NOT selected by matching -> not saved
# =============================================================================

class TestInbuiltNotSelected:
    async def test_unselected_inbuilt_not_saved(self, client, test_db, patched_service):
        await _seed_fg(test_db)
        await _seed_hazard(test_db, "H001", "Existing Fire")
        func = await test_db.hazop_functions.find_one({"function_id": "F001"})
        gw   = await test_db.hazop_guidewords.find_one({"guideword_id": "GW001"})

        patched_service.emb_map = {
            "Existing Fire": np.array([1.0, 0.0, 0.0, 0.0]),
            "Novel Hazard":  np.array([0.0, 1.0, 0.0, 0.0]),
        }
        # LLM returns NO match for the inbuilt hazard -> it survives dedup but isn't selected
        patched_service.llm_return = {"F001|GW001": []}

        body = _body([{"hazard_id": "IB-1", "name": "Novel Hazard", "description": ""}])
        body["combos"] = [{"functionId": str(func["_id"]), "guidewordId": str(gw["_id"])}]

        r = await client.post("/api/v1/semantic-matching/bulk-match", json=body)
        assert r.status_code == 200
        assert r.json()["inbuilt_added"] == 0   # not selected -> not saved

        hazards = await test_db.hazop_hazards.find({"hazop_study_id": STUDY}).to_list(None)
        assert len(hazards) == 1   # only the original