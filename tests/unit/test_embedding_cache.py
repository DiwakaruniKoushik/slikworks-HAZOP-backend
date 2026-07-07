# tests/unit/test_embedding_cache.py
"""
Fast unit tests for SemanticMatchingService embedding-cache + weighting helpers:
  • get_or_compute_embedding      — compute-once-then-cache, hazard prefix, key format
  • compute_function_guideword_embedding — the 60/20/20 weighted combination
  • clear_cache_for_entity / clear_all_cache

No Mongo, no torch, no network. object.__new__ skips __init__; _encode is
replaced with a call-counting fake returning deterministic vectors, so the
cache and weighting arithmetic are asserted directly.
"""

import numpy as np
import pytest

from app.services.semantic_matching_service import SemanticMatchingService


def _svc(encode_fn=None):
    s = object.__new__(SemanticMatchingService)
    s.embeddings_cache = {}
    calls = {"n": 0, "texts": []}

    async def _default_encode(text):
        calls["n"] += 1
        calls["texts"].append(text)
        return np.ones(4, dtype=float)

    s._encode = encode_fn or _default_encode
    s._encode_calls = calls   # test hook
    return s


# =============================================================================
# get_or_compute_embedding
# =============================================================================

class TestGetOrComputeEmbedding:
    async def test_computes_once_then_caches(self):
        s = _svc()
        e1 = await s.get_or_compute_embedding("Braking", "function", "F001")
        e2 = await s.get_or_compute_embedding("Braking", "function", "F001")
        assert s._encode_calls["n"] == 1           # second call served from cache
        assert np.array_equal(e1, e2)
        assert "function:F001" in s.embeddings_cache

    async def test_distinct_keys_compute_separately(self):
        s = _svc()
        await s.get_or_compute_embedding("Braking", "function", "F001")
        await s.get_or_compute_embedding("Fire", "hazard", "H001")
        assert s._encode_calls["n"] == 2
        assert {"function:F001", "hazard:H001"} <= set(s.embeddings_cache.keys())

    async def test_hazard_gets_retrieval_prefix(self):
        s = _svc()
        await s.get_or_compute_embedding("Fire", "hazard", "H001")
        # the text handed to _encode for a hazard carries the retrieval prefix
        assert any("Represent this safety hazard for retrieval:" in t
                   for t in s._encode_calls["texts"])

    async def test_non_hazard_has_no_prefix(self):
        s = _svc()
        await s.get_or_compute_embedding("Braking", "function", "F001")
        assert all("Represent this safety hazard" not in t
                   for t in s._encode_calls["texts"])

    async def test_description_included_in_text(self):
        s = _svc()
        await s.get_or_compute_embedding("Fire", "hazard", "H001", description="thermal")
        assert any("thermal" in t for t in s._encode_calls["texts"])


# =============================================================================
# compute_function_guideword_embedding — 60/20/20 weighting
# =============================================================================

class TestWeightedCombination:
    async def test_weighted_sum(self):
        # Distinct vectors so the weighting is unambiguous:
        #   function  -> [1,0,0,0]
        #   guideword -> [0,1,0,0]
        #   combined  -> [0,0,1,0]  (the _encode(combined_text) result)
        # expected = 0.6*combined + 0.2*function + 0.2*guideword
        #          = [0.2, 0.2, 0.6, 0]
        s = object.__new__(SemanticMatchingService)
        s.embeddings_cache = {}

        async def _fake_get_emb(text, entity_type, entity_id, description=""):
            if entity_type == "function":
                return np.array([1.0, 0, 0, 0])
            if entity_type == "guideword":
                return np.array([0, 1.0, 0, 0])
            return np.zeros(4)
        s.get_or_compute_embedding = _fake_get_emb

        async def _fake_encode(text):     # called for the combined_text
            return np.array([0, 0, 1.0, 0])
        s._encode = _fake_encode

        out = await s.compute_function_guideword_embedding("Braking", "No", "F001", "GW001")
        np.testing.assert_allclose(out, [0.2, 0.2, 0.6, 0.0])


# =============================================================================
# cache clearing
# =============================================================================

class TestCacheClear:
    async def test_clear_cache_for_entity(self):
        s = _svc()
        await s.get_or_compute_embedding("Braking", "function", "F001")
        await s.get_or_compute_embedding("Fire", "hazard", "H001")
        s.clear_cache_for_entity("function", "F001")
        assert "function:F001" not in s.embeddings_cache
        assert "hazard:H001" in s.embeddings_cache      # others untouched

    async def test_clear_cache_for_missing_entity_is_noop(self):
        s = _svc()
        s.clear_cache_for_entity("function", "DOES_NOT_EXIST")  # should not raise
        assert s.embeddings_cache == {}

    async def test_clear_all_cache(self):
        s = _svc()
        await s.get_or_compute_embedding("Braking", "function", "F001")
        await s.get_or_compute_embedding("Fire", "hazard", "H001")
        s.clear_all_cache()
        assert s.embeddings_cache == {}