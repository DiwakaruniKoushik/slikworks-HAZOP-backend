# tests/integration/test_hazop_data_repo.py
"""
Integration tests for the generic _BaseRepository in hazop_data_repo.py, via its
three concrete subclasses (Function/Guideword/Hazard repositories).

Real MongoDB (testcontainer). Marked integration; needs Docker.

Focus:
  • create + _assert_unique (duplicate id -> 400)
  • create_many: SKIPS existing ids (dedup-on-resync) and returns only new ones
    — this is the deliberately-changed behavior; the old version raised. Pinned
    hard so it can't silently regress.
  • update: None fields ignored (partial update) — also documents the limitation
    that you cannot null a field via update.
  • delete / get_by_id / get_by_study_id (order sort) / get_by_entity_id
  • per-subclass wiring (collection name + id field) for all three types.
"""

import pytest
import pytest_asyncio

from app.repos.hazop_data_repo import (
    FunctionRepository, GuidewordRepository, HazardRepository,
)
from app.models.hazop_data import (
    FunctionCreate, FunctionUpdate,
    GuidewordCreate, HazardCreate,
)
from fastapi import HTTPException

pytestmark = pytest.mark.integration

STUDY = "study1"
PROJECT = "proj1"
USER = "user@example.com"


@pytest_asyncio.fixture
def func_repo(test_db):
    return FunctionRepository(test_db)


# =============================================================================
# create + _assert_unique
# =============================================================================

class TestCreate:
    async def test_create_sets_common_fields(self, func_repo):
        created = await func_repo.create(
            FunctionCreate(function_id="F001", name="Control Speed"),
            upload_method="manual", uploaded_by=USER,
            project_id=PROJECT, hazop_study_id=STUDY,
        )
        assert created.function_id == "F001"
        assert created.name == "Control Speed"
        assert created.project_id == PROJECT
        assert created.hazop_study_id == STUDY
        assert created.upload_method == "manual"
        assert created.uploaded_by == USER
        assert created.id is not None

    async def test_duplicate_id_raises_400(self, func_repo):
        f = FunctionCreate(function_id="F001", name="A")
        await func_repo.create(f, "manual", USER, PROJECT, STUDY)
        with pytest.raises(HTTPException) as exc:
            await func_repo.create(
                FunctionCreate(function_id="F001", name="B"),
                "manual", USER, PROJECT, STUDY,
            )
        assert exc.value.status_code == 400
        assert "F001" in exc.value.detail


# =============================================================================
# create_many — the dedup-on-resync behavior (skips existing, returns new only)
# =============================================================================

class TestCreateMany:
    async def test_inserts_all_when_none_exist(self, func_repo):
        created = await func_repo.create_many(
            [FunctionCreate(function_id="F001", name="A"),
             FunctionCreate(function_id="F002", name="B")],
            "manual", USER, PROJECT, STUDY,
        )
        assert len(created) == 2
        assert {c.function_id for c in created} == {"F001", "F002"}

    async def test_skips_existing_ids_returns_only_new(self, func_repo):
        # Pre-seed F001
        await func_repo.create(FunctionCreate(function_id="F001", name="orig"), "manual", USER, PROJECT, STUDY)

        # Resync attempt includes F001 (existing) + F002 (new)
        created = await func_repo.create_many(
            [FunctionCreate(function_id="F001", name="dup-should-skip"),
             FunctionCreate(function_id="F002", name="new")],
            "manual", USER, PROJECT, STUDY,
        )
        # Only F002 is inserted and returned — F001 skipped, NOT raised.
        assert len(created) == 1
        assert created[0].function_id == "F002"

        # F001 keeps its original name (the skipped dup did not overwrite it)
        all_funcs = await func_repo.get_by_study_id(STUDY)
        f001 = next(f for f in all_funcs if f.function_id == "F001")
        assert f001.name == "orig"

    async def test_all_existing_returns_empty(self, func_repo):
        await func_repo.create(FunctionCreate(function_id="F001", name="x"), "manual", USER, PROJECT, STUDY)
        created = await func_repo.create_many(
            [FunctionCreate(function_id="F001", name="dup")],
            "manual", USER, PROJECT, STUDY,
        )
        assert created == []

    async def test_empty_input_returns_empty(self, func_repo):
        assert await func_repo.create_many([], "manual", USER, PROJECT, STUDY) == []


# =============================================================================
# update — partial (None ignored); documents the can't-null limitation
# =============================================================================

class TestUpdate:
    async def test_updates_provided_fields(self, func_repo):
        created = await func_repo.create(FunctionCreate(function_id="F001", name="old"), "manual", USER, PROJECT, STUDY)
        updated = await func_repo.update(str(created.id), FunctionUpdate(name="new"))
        assert updated.name == "new"
        assert updated.function_id == "F001"   # unchanged

    async def test_none_fields_ignored_partial_update(self, func_repo):
        # PINNED LIMITATION: update filters out None, so passing description=None
        # does NOT clear description — None means "leave unchanged", not "set null".
        created = await func_repo.create(
            FunctionCreate(function_id="F001", name="x", description="keep"),
            "manual", USER, PROJECT, STUDY,
        )
        updated = await func_repo.update(str(created.id), FunctionUpdate(name="renamed"))  # description omitted -> None
        assert updated.name == "renamed"
        assert updated.description == "keep"   # NOT nulled

    async def test_invalid_object_id_returns_none(self, func_repo):
        assert await func_repo.update("not-an-objectid", FunctionUpdate(name="x")) is None


# =============================================================================
# delete / get_by_id / get_by_study_id / get_by_entity_id
# =============================================================================

class TestReadDelete:
    async def test_delete_returns_true_then_gone(self, func_repo):
        created = await func_repo.create(FunctionCreate(function_id="F001", name="x"), "manual", USER, PROJECT, STUDY)
        assert await func_repo.delete(str(created.id)) is True
        assert await func_repo.get_by_id(str(created.id)) is None

    async def test_delete_invalid_id_returns_false(self, func_repo):
        assert await func_repo.delete("not-an-objectid") is False

    async def test_get_by_study_id_sorted_by_order(self, func_repo):
        # create() sets order=0 for all, so seed via create_many which assigns order by index
        await func_repo.create_many(
            [FunctionCreate(function_id="F001", name="first"),
             FunctionCreate(function_id="F002", name="second"),
             FunctionCreate(function_id="F003", name="third")],
            "manual", USER, PROJECT, STUDY,
        )
        funcs = await func_repo.get_by_study_id(STUDY)
        assert [f.function_id for f in funcs] == ["F001", "F002", "F003"]

    async def test_get_by_entity_id(self, func_repo):
        await func_repo.create(FunctionCreate(function_id="F042", name="x"), "manual", USER, PROJECT, STUDY)
        found = await func_repo.get_by_entity_id(STUDY, "F042")
        assert found is not None
        assert found.function_id == "F042"

    async def test_get_by_entity_id_missing_returns_none(self, func_repo):
        assert await func_repo.get_by_entity_id(STUDY, "NOPE") is None

    async def test_get_by_id_invalid_returns_none(self, func_repo):
        assert await func_repo.get_by_id("not-an-objectid") is None


# =============================================================================
# Per-subclass wiring — each concrete repo targets the right collection + id field
# =============================================================================

class TestSubclassWiring:
    async def test_guideword_repo_wiring(self, test_db):
        repo = GuidewordRepository(test_db)
        created = await repo.create(GuidewordCreate(guideword_id="GW001", name="No"), "manual", USER, PROJECT, STUDY)
        assert created.guideword_id == "GW001"
        # landed in the guidewords collection
        assert await test_db.hazop_guidewords.find_one({"guideword_id": "GW001"}) is not None
        assert await repo.get_by_guideword_id(STUDY, "GW001") is not None

    async def test_hazard_repo_wiring(self, test_db):
        repo = HazardRepository(test_db)
        created = await repo.create(HazardCreate(hazard_id="H001", name="Fire"), "manual", USER, PROJECT, STUDY)
        assert created.hazard_id == "H001"
        assert await test_db.hazop_hazards.find_one({"hazard_id": "H001"}) is not None
        assert await repo.get_by_hazard_id(STUDY, "H001") is not None