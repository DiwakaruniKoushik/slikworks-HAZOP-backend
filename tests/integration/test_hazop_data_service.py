# tests/integration/test_hazop_data_service.py
"""
Integration tests for HazopDataService (sits on hazop_data_repo, tested separately).

Real MongoDB (testcontainer). Marked integration; needs Docker.

Two kinds of coverage here:
  • Passthrough completeness — bulk create count/type, get, update, delete, and
    the 404-on-missing paths. (Low marginal signal over the repo tests, included
    for full coverage.)
  • Real logic — update_hazard: TRIGGERS the mapping cascade on an id-change,
    does NOT trigger it on a name-only change, and SWALLOWS a cascade failure
    without rolling back the hazard update (deliberate per the code comment).

The cascade's internal correctness (the nested hazardId bug) is the REPO's
concern and is already captured by the xfail in test_hazard_mapping_repo. These
service tests assert the trigger + the parts of the cascade that work today
(hazard_ids array + metadata key), not the nested field — one bug, one xfail.
"""

import pytest
import pytest_asyncio

from app.services.hazop_data_service import HazopDataService
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.models.hazop_data import (
    FunctionCreate, FunctionUpdate,
    GuidewordCreate,
    HazardCreate, HazardUpdate,
)
from fastapi import HTTPException

pytestmark = pytest.mark.integration

STUDY = "study1"
PROJECT = "proj1"
USER = "user@example.com"


@pytest_asyncio.fixture
def svc(test_db):
    return HazopDataService(test_db)


# =============================================================================
# BULK CREATE — count / data_type / items
# =============================================================================

class TestBulkCreate:
    async def test_functions_bulk_reports_count_and_type(self, svc):
        resp = await svc.create_functions_bulk(
            [FunctionCreate(function_id="F001", name="A"),
             FunctionCreate(function_id="F002", name="B")],
            "manual", USER, PROJECT, STUDY,
        )
        assert resp.success is True
        assert resp.data_type == "functions"
        assert resp.count == 2
        assert len(resp.items) == 2

    async def test_guidewords_bulk(self, svc):
        resp = await svc.create_guidewords_bulk(
            [GuidewordCreate(guideword_id="GW001", name="No")],
            "manual", USER, PROJECT, STUDY,
        )
        assert resp.data_type == "guidewords"
        assert resp.count == 1

    async def test_hazards_bulk(self, svc):
        resp = await svc.create_hazards_bulk(
            [HazardCreate(hazard_id="H001", name="Fire")],
            "manual", USER, PROJECT, STUDY,
        )
        assert resp.data_type == "hazards"
        assert resp.count == 1

    async def test_bulk_skips_duplicates_count_reflects_new_only(self, svc):
        # create_many skips existing ids -> count reflects only newly inserted
        await svc.create_functions_bulk(
            [FunctionCreate(function_id="F001", name="orig")], "manual", USER, PROJECT, STUDY)
        resp = await svc.create_functions_bulk(
            [FunctionCreate(function_id="F001", name="dup"),
             FunctionCreate(function_id="F002", name="new")],
            "manual", USER, PROJECT, STUDY,
        )
        assert resp.count == 1   # only F002


# =============================================================================
# GET / UPDATE / DELETE + 404 paths
# =============================================================================

class TestCrud:
    async def test_get_functions_by_study(self, svc):
        await svc.create_functions_bulk(
            [FunctionCreate(function_id="F001", name="A")], "manual", USER, PROJECT, STUDY)
        funcs = await svc.get_functions_by_study(STUDY)
        assert len(funcs) == 1
        assert funcs[0].function_id == "F001"

    async def test_update_function(self, svc):
        await svc.create_functions_bulk(
            [FunctionCreate(function_id="F001", name="old")], "manual", USER, PROJECT, STUDY)
        created = (await svc.get_functions_by_study(STUDY))[0]
        updated = await svc.update_function(created.id, FunctionUpdate(name="new"))
        assert updated.name == "new"

    async def test_update_missing_function_raises_404(self, svc):
        # A valid-but-nonexistent ObjectId
        with pytest.raises(HTTPException) as exc:
            await svc.update_function("507f1f77bcf86cd799439011", FunctionUpdate(name="x"))
        assert exc.value.status_code == 404

    async def test_delete_function(self, svc):
        await svc.create_functions_bulk(
            [FunctionCreate(function_id="F001", name="A")], "manual", USER, PROJECT, STUDY)
        created = (await svc.get_functions_by_study(STUDY))[0]
        result = await svc.delete_function(created.id)
        assert "deleted" in result["message"].lower()
        assert await svc.get_functions_by_study(STUDY) == []

    async def test_delete_missing_function_raises_404(self, svc):
        with pytest.raises(HTTPException) as exc:
            await svc.delete_function("507f1f77bcf86cd799439011")
        assert exc.value.status_code == 404


# =============================================================================
# RESPONSE CONVERTERS — snake->camel, _id -> id (direct assertion)
# =============================================================================

class TestResponseConverters:
    async def test_function_response_shape(self, svc):
        await svc.create_functions_bulk(
            [FunctionCreate(function_id="F001", name="Control Speed")], "manual", USER, PROJECT, STUDY)
        resp = (await svc.get_functions_by_study(STUDY))[0]
        # id is a string, function_id present, study context carried
        assert isinstance(resp.id, str)
        assert resp.function_id == "F001"
        assert resp.hazop_study_id == STUDY


# =============================================================================
# update_hazard — the real logic: cascade trigger + failure swallowing
# =============================================================================

class TestUpdateHazardCascade:
    async def _seed_hazard_and_mapping(self, svc, test_db):
        """Create a hazard H001 and a mapping that references it, so an
        id-rename has something to cascade to."""
        await svc.create_hazards_bulk(
            [HazardCreate(hazard_id="H001", name="Fire")], "manual", USER, PROJECT, STUDY)
        hazard = (await svc.get_hazards_by_study(STUDY))[0]

        mapping_repo = HazardMappingRepository(test_db)
        await mapping_repo.bulk_upsert(STUDY, PROJECT, USER, [{
            "function_id": "F001", "guideword_id": "GW001",
            "hazard_ids": ["H001"],
            "hazard_metadata": {"H001": {
                "hazardId": "H001", "overrideType": "manual",
            }},
            "override_type": "manual", "notes": None,
        }])
        return hazard, mapping_repo

    async def test_id_change_triggers_cascade(self, svc, test_db):
        hazard, mapping_repo = await self._seed_hazard_and_mapping(svc, test_db)

        # Rename H001 -> H042
        await svc.update_hazard(hazard.id, HazardUpdate(hazard_id="H042", name="Fire"))

        # Cascade fired: the mapping's hazard_ids array + metadata KEY renamed.
        # (Nested-field correctness is the repo's concern — see repo xfail.)
        m = (await mapping_repo.get_by_study_id(STUDY))[0]
        assert "H042" in m.hazard_ids and "H001" not in m.hazard_ids
        assert "H042" in m.hazard_metadata and "H001" not in m.hazard_metadata

    async def test_name_only_change_does_not_touch_mappings(self, svc, test_db):
        hazard, mapping_repo = await self._seed_hazard_and_mapping(svc, test_db)

        # Change only the name — id stays H001, so no cascade.
        await svc.update_hazard(hazard.id, HazardUpdate(name="Thermal Event"))

        m = (await mapping_repo.get_by_study_id(STUDY))[0]
        assert m.hazard_ids == ["H001"]   # untouched

    async def test_cascade_failure_does_not_rollback_hazard(self, svc, test_db, monkeypatch):
        # Deliberate behavior: if the mapping cascade throws, the hazard update
        # is NOT rolled back (the service catches, prints, continues).
        hazard, _ = await self._seed_hazard_and_mapping(svc, test_db)

        async def _boom(*a, **k):
            raise RuntimeError("cascade blew up")
        monkeypatch.setattr(svc.hazard_mapping_repo, "update_hazard_references", _boom)

        # Should NOT raise despite the cascade failing.
        result = await svc.update_hazard(hazard.id, HazardUpdate(hazard_id="H042", name="Fire"))

        # Hazard update itself succeeded and persisted.
        assert result.hazard_id == "H042"
        refetched = await svc.hazard_repo.get_by_id(hazard.id)
        assert refetched.hazard_id == "H042"