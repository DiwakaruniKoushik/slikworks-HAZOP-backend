# tests/unit/test_semantic_matching_singleton.py
"""
Tests for the semantic-matching singleton (get_semantic_service,
set_preloaded_model).

No Mongo, no torch. The singleton holds PROCESS-GLOBAL state
(_semantic_service, _preloaded_model), so a fixture resets those globals before
each test to prevent leakage between tests.

To keep this torch-free, SemanticMatchingService is patched in the singleton
module so get_semantic_service constructs a lightweight fake instead of the real
service (whose __init__ loads the 1.3GB model). That's the correct unit boundary:
this module's responsibility is lifecycle/caching, not model loading.
"""

import pytest

from app.services import semantic_matching_singleton as singleton


class _FakeService:
    """Stand-in for SemanticMatchingService — records db swaps, holds a model."""
    def __init__(self, db):
        self.db = db
        self.model = "REAL_MODEL_FROM_INIT"   # sentinel: what __init__ would set
        self.set_db_calls = []

    def set_db(self, db):
        self.db = db
        self.set_db_calls.append(db)


@pytest.fixture(autouse=True)
def _reset_singleton_globals(monkeypatch):
    """Zero the module globals before each test + patch the service class so the
    real model never loads."""
    monkeypatch.setattr(singleton, "_semantic_service", None, raising=False)
    monkeypatch.setattr(singleton, "_preloaded_model", None, raising=False)
    monkeypatch.setattr(singleton, "SemanticMatchingService", _FakeService)
    yield


# =============================================================================
# get_semantic_service — singleton contract
# =============================================================================

class TestSingletonContract:
    async def test_first_call_constructs_instance(self):
        svc = await singleton.get_semantic_service(db="db1")
        assert isinstance(svc, _FakeService)
        assert svc.db == "db1"

    async def test_second_call_returns_same_instance(self):
        first = await singleton.get_semantic_service(db="db1")
        second = await singleton.get_semantic_service(db="db2")
        assert first is second       # SAME instance, not a new one

    async def test_second_call_swaps_db(self):
        first = await singleton.get_semantic_service(db="db1")
        await singleton.get_semantic_service(db="db2")
        # existing instance's db updated via set_db
        assert first.db == "db2"
        assert first.set_db_calls == ["db2"]


# =============================================================================
# set_preloaded_model — injection on first construct
# =============================================================================

class TestPreloadedModel:
    async def test_preloaded_model_injected_on_first_call(self):
        singleton.set_preloaded_model("PRELOADED_MODEL")
        svc = await singleton.get_semantic_service(db="db1")
        # The preloaded model overwrites whatever __init__ set.
        assert svc.model == "PRELOADED_MODEL"

    async def test_no_preloaded_model_keeps_init_model(self):
        # No preload registered -> service keeps what __init__ set.
        svc = await singleton.get_semantic_service(db="db1")
        assert svc.model == "REAL_MODEL_FROM_INIT"

    async def test_preloaded_model_only_injected_on_construct_not_reuse(self):
        # First call with no preload -> keeps init model.
        first = await singleton.get_semantic_service(db="db1")
        assert first.model == "REAL_MODEL_FROM_INIT"
        # Register preload AFTER instance exists, call again -> instance reused,
        # model NOT retroactively swapped (injection only happens on construct).
        singleton.set_preloaded_model("LATE_MODEL")
        second = await singleton.get_semantic_service(db="db2")
        assert second is first
        assert second.model == "REAL_MODEL_FROM_INIT"   # unchanged