# tests/integration/test_semantic_matching_simple_routes.py
"""
Route-level tests for the simpler semantic_matching.py endpoints:
match-hazards (GET), match-hazards-with-override (GET),
calculate-confidence (POST, query params), precompute-embeddings (POST, query param).
(bulk_match is in test_semantic_matching_routes.py.)

Full FastAPI stack via `client`. get_semantic_service stubbed with a fake so no
model/torch loads. All four take QUERY parameters (not JSON bodies).

CONTRACT NOTE: match-hazards-with-override, calculate-confidence, and
precompute-embeddings catch errors and return HTTP 200 with an error field
rather than a 4xx/5xx. match-hazards does NOT swallow — it has no try/except.
Tests assert response SHAPE, which is the real frontend contract.
"""

import pytest
import pytest_asyncio

STUDY = "study1"


class _FakeSemanticService:
    def __init__(self):
        self.calls = {}
        self.embeddings_cache = {"k1": 1, "k2": 2}   # for precompute cache_size

    async def find_matching_hazards(self, hazop_study_id, function_id, guideword_id,
                                    top_k=10, absolute_threshold=0.3,
                                    relative_threshold=0.3, use_relative_threshold=True):
        self.calls["find"] = True
        return [{"hazard_id": "H001", "hazard_name": "Loss of braking",
                 "similarity_score": 0.88, "source": "semantic"}]

    async def match_hazards_with_override_check(self, hazop_study_id, function_id,
                                                guideword_id, top_k=10,
                                                absolute_threshold=0.3,
                                                relative_threshold=0.3,
                                                use_llm_fallback=True):
        self.calls["override_check"] = True
        return {"method": "semantic", "total_matches": 1,
                "matches": [{"hazard_id": "H001", "hazard_name": "Loss of braking"}]}

    async def calculate_confidence_for_hazards(self, hazop_study_id, function_id,
                                               guideword_id, hazard_ids):
        self.calls["confidence"] = True
        return {hid: 0.75 for hid in hazard_ids}

    async def batch_compute_embeddings(self, hazop_study_id):
        self.calls["precompute"] = True
        return None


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


# =============================================================================
# GET /match-hazards  (no error swallowing)
# =============================================================================

class TestMatchHazards:
    async def test_returns_matches(self, client, fake_service):
        r = await client.get("/api/v1/semantic-matching/match-hazards", params={
            "hazop_study_id": STUDY, "function_id": "F001", "guideword_id": "GW001",
        })
        assert r.status_code == 200
        body = r.json()
        assert body["total_matches"] == 1
        assert body["matches"][0]["hazard_id"] == "H001"
        assert "parameters" in body      # echoes the query params
        assert fake_service.calls.get("find") is True

    async def test_default_params_applied(self, client, fake_service):
        r = await client.get("/api/v1/semantic-matching/match-hazards", params={
            "hazop_study_id": STUDY, "function_id": "F001", "guideword_id": "GW001",
        })
        params = r.json()["parameters"]
        assert params["top_k"] == 10                    # route default
        assert params["use_relative_threshold"] is True

    async def test_missing_required_query_422(self, client, fake_service):
        # function_id + guideword_id omitted -> FastAPI validation 422
        r = await client.get("/api/v1/semantic-matching/match-hazards", params={
            "hazop_study_id": STUDY,
        })
        assert r.status_code == 422


# =============================================================================
# GET /match-hazards-with-override  (swallows errors -> success:False)
# =============================================================================

class TestMatchWithOverride:
    async def test_returns_shape(self, client, fake_service):
        r = await client.get("/api/v1/semantic-matching/match-hazards-with-override", params={
            "hazop_study_id": STUDY, "function_id": "F001", "guideword_id": "GW001",
        })
        assert r.status_code == 200
        body = r.json()
        assert body["totalMatches"] == 1
        assert body["matchingStrategy"] == "semantic"
        assert body["matches"][0]["hazard_id"] == "H001"

    async def test_service_error_returns_200_with_success_false(self, client, fake_service, monkeypatch):
        # Force the service method to raise -> route swallows into success:False
        async def _boom(**k):
            raise RuntimeError("service exploded")
        monkeypatch.setattr(fake_service, "match_hazards_with_override_check", _boom)

        r = await client.get("/api/v1/semantic-matching/match-hazards-with-override", params={
            "hazop_study_id": STUDY, "function_id": "F001", "guideword_id": "GW001",
        })
        assert r.status_code == 200          # NOT a 500 — swallowed
        body = r.json()
        assert body["success"] is False
        assert "exploded" in body["error"]
        assert body["matches"] == []


# =============================================================================
# POST /calculate-confidence  (query params, swallows errors)
# =============================================================================

class TestCalculateConfidence:
    async def test_returns_confidence_scores(self, client, fake_service):
        r = await client.post("/api/v1/semantic-matching/calculate-confidence", params={
            "hazop_study_id": STUDY, "function_id": "F001", "guideword_id": "GW001",
            "hazard_ids": ["H001", "H002"],   # httpx repeats the key for a list
        })
        assert r.status_code == 200
        body = r.json()
        assert body["hazard_confidences"] == {"H001": 0.75, "H002": 0.75}
        assert body["average_confidence"] == 0.75
        assert body["max_confidence"] == 0.75
        assert body["total_hazards"] == 2

    async def test_empty_scores_message(self, client, fake_service, monkeypatch):
        async def _empty(**k):
            return {}
        monkeypatch.setattr(fake_service, "calculate_confidence_for_hazards", _empty)
        r = await client.post("/api/v1/semantic-matching/calculate-confidence", params={
            "hazop_study_id": STUDY, "function_id": "F001", "guideword_id": "GW001",
            "hazard_ids": ["H001"],
        })
        assert r.status_code == 200
        body = r.json()
        assert body["hazard_confidences"] == {}
        assert body["average_confidence"] is None

    async def test_service_error_returns_error_shape(self, client, fake_service, monkeypatch):
        async def _boom(**k):
            raise RuntimeError("confidence failed")
        monkeypatch.setattr(fake_service, "calculate_confidence_for_hazards", _boom)
        r = await client.post("/api/v1/semantic-matching/calculate-confidence", params={
            "hazop_study_id": STUDY, "function_id": "F001", "guideword_id": "GW001",
            "hazard_ids": ["H001"],
        })
        assert r.status_code == 200
        assert "confidence failed" in r.json()["error"]


# =============================================================================
# POST /precompute-embeddings  (query param, swallows errors)
# =============================================================================

class TestPrecomputeEmbeddings:
    async def test_precompute_success(self, client, fake_service):
        r = await client.post("/api/v1/semantic-matching/precompute-embeddings", params={
            "hazop_study_id": STUDY,
        })
        assert r.status_code == 200
        body = r.json()
        assert "pre-computed" in body["message"]
        assert body["cache_size"] == 2      # from fake embeddings_cache
        assert fake_service.calls.get("precompute") is True

    async def test_precompute_error_swallowed(self, client, fake_service, monkeypatch):
        async def _boom(study_id):
            raise RuntimeError("embed failed")
        monkeypatch.setattr(fake_service, "batch_compute_embeddings", _boom)
        r = await client.post("/api/v1/semantic-matching/precompute-embeddings", params={
            "hazop_study_id": STUDY,
        })
        assert r.status_code == 200
        assert "Failed" in r.json()["message"]
        assert r.json()["cache_size"] == 0