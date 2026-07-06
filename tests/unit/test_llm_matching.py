# tests/unit/test_llm_matching.py
"""
LLM failure-mode tests for SemanticMatchingService.match_hazards_with_llm.

Stubs the Anthropic HTTP call with respx so we control exactly what "Claude"
returns — garbage, 503, timeout, empty — WITHOUT hitting the real API or paying
tokens. No Mongo, no torch, no model load.

The method returns (matches, llm_succeeded). The critical contract:
  • llm_succeeded=True  + [] -> LLM ran fine, genuinely no matches (NO fallback)
  • llm_succeeded=False       -> LLM failed (caller SHOULD fall back to embeddings)
Confusing these two is the subtle bug these tests exist to prevent.

The service is instantiated via object.__new__ to BYPASS __init__ — __init__ now
loads the 1.3GB SentenceTransformer model, and match_hazards_with_llm never
touches self.model or the repos, only `settings` and its arguments. So a
model-free instance is correct and keeps these as true unit tests.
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


def _service() -> SemanticMatchingService:
    """A model-free service instance (bypasses __init__, so no torch/model load)."""
    return object.__new__(SemanticMatchingService)


def _anthropic_text_response(text: str) -> httpx.Response:
    """Shape a 200 response the way the Anthropic messages API returns it."""
    return httpx.Response(200, json={"content": [{"type": "text", "text": text}]})


@pytest.fixture(autouse=True)
def _set_api_key(monkeypatch):
    """Most tests need a key present so the method proceeds to the HTTP call.
    (The no-key case overrides this explicitly.)"""
    monkeypatch.setattr(sms_module.settings, "ANTHROPIC_API_KEY", "test-key", raising=False)
    monkeypatch.setattr(sms_module.settings, "LLM_MODEL", "claude-sonnet-4-6", raising=False)


# =============================================================================
# OUT OF SERVICE
# =============================================================================

class TestLLMOutOfService:
    @respx.mock
    async def test_non_200_returns_failure(self):
        respx.post(ANTHROPIC_URL).mock(return_value=httpx.Response(503))
        matches, ok = await _service().match_hazards_with_llm(
            "Braking", "No", HAZARDS,
        )
        assert matches == []
        assert ok is False       # failure -> caller should fall back

    @respx.mock
    async def test_timeout_returns_failure(self):
        respx.post(ANTHROPIC_URL).mock(side_effect=httpx.ReadTimeout("timed out"))
        matches, ok = await _service().match_hazards_with_llm("Braking", "No", HAZARDS)
        assert matches == []
        assert ok is False

    @respx.mock
    async def test_connection_error_returns_failure(self):
        respx.post(ANTHROPIC_URL).mock(side_effect=httpx.ConnectError("no route"))
        matches, ok = await _service().match_hazards_with_llm("Braking", "No", HAZARDS)
        assert matches == []
        assert ok is False


# =============================================================================
# MALFORMED / UNEXPECTED OUTPUT
# =============================================================================

class TestMalformedOutput:
    @respx.mock
    async def test_non_json_text_returns_failure(self):
        respx.post(ANTHROPIC_URL).mock(
            return_value=_anthropic_text_response("I'm not going to answer in JSON, sorry.")
        )
        matches, ok = await _service().match_hazards_with_llm("Braking", "No", HAZARDS)
        assert matches == []
        assert ok is False       # JSONDecodeError caught -> failure

    @respx.mock
    async def test_json_not_a_list_returns_failure(self):
        # Valid JSON, wrong shape (object instead of array)
        respx.post(ANTHROPIC_URL).mock(
            return_value=_anthropic_text_response('{"unexpected": "shape"}')
        )
        matches, ok = await _service().match_hazards_with_llm("Braking", "No", HAZARDS)
        assert matches == []
        assert ok is False

    @respx.mock
    async def test_markdown_fenced_json_is_stripped_and_parsed(self):
        # Claude sometimes wraps JSON in ```json fences — the code strips them.
        fenced = '```json\n[{"hazard_id": "H001", "confidence": 0.95, "reason": "direct"}]\n```'
        respx.post(ANTHROPIC_URL).mock(return_value=_anthropic_text_response(fenced))
        matches, ok = await _service().match_hazards_with_llm("Braking", "No", HAZARDS)
        assert ok is True
        assert len(matches) == 1
        assert matches[0]["hazard_id"] == "H001"


# =============================================================================
# VALID RESPONSES — including the "ran fine, no matches" case
# =============================================================================

class TestValidResponses:
    @respx.mock
    async def test_empty_array_is_success_not_failure(self):
        # THE critical distinction: [] with ok=True means "no matches", NOT failure.
        respx.post(ANTHROPIC_URL).mock(return_value=_anthropic_text_response("[]"))
        matches, ok = await _service().match_hazards_with_llm("Braking", "No", HAZARDS)
        assert matches == []
        assert ok is True        # must NOT be False — no fallback should occur

    @respx.mock
    async def test_valid_matches_returned(self):
        body = json.dumps([
            {"hazard_id": "H001", "confidence": 0.95, "reason": "loss of braking"},
            {"hazard_id": "H002", "confidence": 0.85, "reason": "acceleration"},
        ])
        respx.post(ANTHROPIC_URL).mock(return_value=_anthropic_text_response(body))
        matches, ok = await _service().match_hazards_with_llm("Braking", "No", HAZARDS)
        assert ok is True
        assert {m["hazard_id"] for m in matches} == {"H001", "H002"}
        assert matches[0]["source"] == "llm_matching"

    @respx.mock
    async def test_low_confidence_items_filtered(self):
        # confidence < 0.8 must be dropped
        body = json.dumps([
            {"hazard_id": "H001", "confidence": 0.95, "reason": "keep"},
            {"hazard_id": "H002", "confidence": 0.50, "reason": "drop"},
        ])
        respx.post(ANTHROPIC_URL).mock(return_value=_anthropic_text_response(body))
        matches, ok = await _service().match_hazards_with_llm("Braking", "No", HAZARDS)
        assert ok is True
        assert {m["hazard_id"] for m in matches} == {"H001"}

    @respx.mock
    async def test_unknown_hazard_id_filtered(self):
        # An id not in the provided hazard pool must be dropped
        body = json.dumps([
            {"hazard_id": "H999", "confidence": 0.95, "reason": "hallucinated id"},
        ])
        respx.post(ANTHROPIC_URL).mock(return_value=_anthropic_text_response(body))
        matches, ok = await _service().match_hazards_with_llm("Braking", "No", HAZARDS)
        assert ok is True
        assert matches == []


# =============================================================================
# NO API KEY — short-circuit before any HTTP call
# =============================================================================

class TestNoApiKey:
    @respx.mock
    async def test_missing_key_returns_failure_without_calling(self, monkeypatch):
        monkeypatch.setattr(sms_module.settings, "ANTHROPIC_API_KEY", "", raising=False)
        route = respx.post(ANTHROPIC_URL).mock(return_value=httpx.Response(200))
        matches, ok = await _service().match_hazards_with_llm("Braking", "No", HAZARDS)
        assert matches == []
        assert ok is False
        assert not route.called   # never hit the network

    @respx.mock
    async def test_no_hazards_returns_success_empty(self, monkeypatch):
        # No hazards to match against -> ([], True): nothing to do, not a failure.
        route = respx.post(ANTHROPIC_URL).mock(return_value=httpx.Response(200))
        matches, ok = await _service().match_hazards_with_llm("Braking", "No", [])
        assert matches == []
        assert ok is True
        assert not route.called