# tests/unit/test_llm_batch_matching.py
"""
Batch LLM tests for SemanticMatchingService.match_hazards_batch_llm.

respx-stubbed, no Mongo, no torch (object.__new__ bypass). asyncio.sleep is
monkeypatched to a no-op so retry/backoff logic runs without real waits.

Returns Dict[result_key -> List[matches]] where result_key is
f"{function_id}|{guideword_id}". The critical contract:
  • a FAILED batch's combos are ABSENT from the dict — that absence is how the
    caller (bulk_match) knows to fall back to embeddings for them.
  • a batch that returns [] for a combo is PRESENT with an empty list (ran fine).
"""

import json

import httpx
import pytest
import respx

from app.services.semantic_matching_service import SemanticMatchingService
from app.services import semantic_matching_service as sms_module

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"

HAZARDS = [
    {"hazard_id": "H001", "hazard_name": "Loss of braking", "hazard_description": ""},
    {"hazard_id": "H002", "hazard_name": "Unintended acceleration", "hazard_description": ""},
]

COMBOS = [
    {"function_id": "F001", "guideword_id": "GW001",
     "function_name": "Braking", "guideword_name": "No"},
    {"function_id": "F002", "guideword_id": "GW001",
     "function_name": "Acceleration", "guideword_name": "More"},
]


def _service() -> SemanticMatchingService:
    return object.__new__(SemanticMatchingService)


def _batch_response(mapping: dict) -> httpx.Response:
    """Shape a 200 the way the batch prompt expects: a JSON object keyed
    combo_1, combo_2, ... serialized inside the Anthropic text field."""
    return httpx.Response(200, json={"content": [{"type": "text", "text": json.dumps(mapping)}]})


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(sms_module.settings, "ANTHROPIC_API_KEY", "test-key", raising=False)
    monkeypatch.setattr(sms_module.settings, "LLM_MODEL", "claude-sonnet-4-6", raising=False)
    # No-op sleep so retry backoff doesn't actually wait.
    async def _no_sleep(*a, **k):
        return None
    monkeypatch.setattr(sms_module.asyncio, "sleep", _no_sleep)


# =============================================================================
# SUCCESS
# =============================================================================

class TestBatchSuccess:
    @respx.mock
    async def test_all_combos_matched(self):
        respx.post(ANTHROPIC_URL).mock(return_value=_batch_response({
            "combo_1": [{"hazard_id": "H001", "confidence": 0.95, "reason": "x"}],
            "combo_2": [{"hazard_id": "H002", "confidence": 0.90, "reason": "y"}],
        }))
        out = await _service().match_hazards_batch_llm(COMBOS, HAZARDS)
        assert set(out.keys()) == {"F001|GW001", "F002|GW001"}
        assert out["F001|GW001"][0]["hazard_id"] == "H001"
        assert out["F002|GW001"][0]["hazard_id"] == "H002"

    @respx.mock
    async def test_combo_with_empty_matches_is_present(self):
        # combo_2 legitimately has no matches -> present with [], NOT absent.
        respx.post(ANTHROPIC_URL).mock(return_value=_batch_response({
            "combo_1": [{"hazard_id": "H001", "confidence": 0.95, "reason": "x"}],
            "combo_2": [],
        }))
        out = await _service().match_hazards_batch_llm(COMBOS, HAZARDS)
        assert out["F002|GW001"] == []          # present, empty
        assert "F002|GW001" in out

    @respx.mock
    async def test_low_confidence_and_unknown_id_filtered(self):
        respx.post(ANTHROPIC_URL).mock(return_value=_batch_response({
            "combo_1": [
                {"hazard_id": "H001", "confidence": 0.95, "reason": "keep"},
                {"hazard_id": "H002", "confidence": 0.40, "reason": "drop-low-conf"},
            ],
            "combo_2": [
                {"hazard_id": "H999", "confidence": 0.99, "reason": "drop-unknown-id"},
            ],
        }))
        out = await _service().match_hazards_batch_llm(COMBOS, HAZARDS)
        assert {m["hazard_id"] for m in out["F001|GW001"]} == {"H001"}
        assert out["F002|GW001"] == []          # unknown id dropped -> empty


# =============================================================================
# FAILURE — failed batch's combos are ABSENT (caller falls back for them)
# =============================================================================

class TestBatchFailure:
    @respx.mock
    async def test_non_200_leaves_combos_absent(self):
        respx.post(ANTHROPIC_URL).mock(return_value=httpx.Response(503))
        out = await _service().match_hazards_batch_llm(COMBOS, HAZARDS)
        # Batch failed -> no result keys -> caller will embed-fallback these.
        assert "F001|GW001" not in out
        assert "F002|GW001" not in out

    @respx.mock
    async def test_malformed_json_leaves_combos_absent(self):
        respx.post(ANTHROPIC_URL).mock(
            return_value=httpx.Response(200, json={"content": [{"type": "text", "text": "not json"}]})
        )
        out = await _service().match_hazards_batch_llm(COMBOS, HAZARDS)
        assert out == {} or ("F001|GW001" not in out and "F002|GW001" not in out)

    @respx.mock
    async def test_timeout_every_attempt_gives_up_cleanly(self):
        respx.post(ANTHROPIC_URL).mock(side_effect=httpx.ReadTimeout("always slow"))
        out = await _service().match_hazards_batch_llm(COMBOS, HAZARDS)
        # Exhausted retries -> combos absent, no crash.
        assert "F001|GW001" not in out
        assert "F002|GW001" not in out


# =============================================================================
# RETRY — first attempt times out, second succeeds
# =============================================================================

class TestBatchRetry:
    @respx.mock
    async def test_retry_then_succeed(self):
        calls = {"n": 0}

        def _first_timeout_then_ok(request):
            calls["n"] += 1
            if calls["n"] == 1:
                raise httpx.ReadTimeout("first attempt slow")
            return _batch_response({
                "combo_1": [{"hazard_id": "H001", "confidence": 0.95, "reason": "recovered"}],
                "combo_2": [],
            })

        respx.post(ANTHROPIC_URL).mock(side_effect=_first_timeout_then_ok)
        out = await _service().match_hazards_batch_llm(COMBOS, HAZARDS)

        assert calls["n"] >= 2                       # retried
        assert out["F001|GW001"][0]["hazard_id"] == "H001"   # recovered on retry


# =============================================================================
# EMPTY GUARDS — short-circuit without calling
# =============================================================================

class TestBatchGuards:
    @respx.mock
    async def test_no_combos_returns_empty_without_calling(self):
        route = respx.post(ANTHROPIC_URL).mock(return_value=httpx.Response(200))
        out = await _service().match_hazards_batch_llm([], HAZARDS)
        assert out == {}
        assert not route.called

    @respx.mock
    async def test_no_hazards_returns_empty_without_calling(self):
        route = respx.post(ANTHROPIC_URL).mock(return_value=httpx.Response(200))
        out = await _service().match_hazards_batch_llm(COMBOS, [])
        assert out == {}
        assert not route.called

    @respx.mock
    async def test_no_api_key_returns_empty_without_calling(self, monkeypatch):
        monkeypatch.setattr(sms_module.settings, "ANTHROPIC_API_KEY", "", raising=False)
        route = respx.post(ANTHROPIC_URL).mock(return_value=httpx.Response(200))
        out = await _service().match_hazards_batch_llm(COMBOS, HAZARDS)
        assert out == {}
        assert not route.called