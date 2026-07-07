# tests/integration/test_hazard_mapping_service_db.py
"""
Integration tests for HazardMappingService's DB-touching methods (the pure
helpers _merge_metadata/_build_hazard_metadata are covered in the fast tier).

Real MongoDB (testcontainer). Marked integration; needs Docker.

Covers create/update/get/delete overrides + add_comment, and the two real-logic
branches:
  • _validate_hazards — referencing a hazard not in the study -> 404
  • _to_response enrichment — looks up hazard names, merges metadata, and SKIPS
    hazards that no longer exist (per-hazard `continue`, not per-mapping failure)
"""

import pytest
import pytest_asyncio

from app.services.hazard_mapping_service import HazardMappingService
from app.repos.hazop_data_repo import HazardRepository
from app.models.hazop_data import HazardCreate
from app.models.hazard_mapping import (
    HazardMappingCreate, HazardMappingUpdate, AddCommentRequest,
)
from fastapi import HTTPException

pytestmark = pytest.mark.integration

STUDY = "study1"
PROJECT = "proj1"
USER = "user@example.com"


@pytest_asyncio.fixture
def svc(test_db):
    return HazardMappingService(test_db)


@pytest_asyncio.fixture
async def seed_hazards(test_db):
    """Seed hazards into the study so _validate_hazards passes. Returns a
    callable so a test can seed exactly the ids it needs."""
    repo = HazardRepository(test_db)

    async def _seed(*hazard_ids: str):
        for hid in hazard_ids:
            await repo.create(
                HazardCreate(hazard_id=hid, name=f"Hazard {hid}"),
                "manual", USER, PROJECT, STUDY,
            )
    return _seed


def _create_payload(hazard_ids: list[str], function_id="F001", guideword_id="GW001") -> HazardMappingCreate:
    return HazardMappingCreate(
        project_id=PROJECT, hazop_study_id=STUDY,
        function_id=function_id, guideword_id=guideword_id,
        hazard_ids=hazard_ids, created_by=USER,
    )


# =============================================================================
# create_override — dedup, validation, persist
# =============================================================================

class TestCreateOverride:
    async def test_creates_and_enriches(self, svc, seed_hazards):
        await seed_hazards("H001", "H002")
        resp = await svc.create_override(_create_payload(["H001", "H002"]))
        assert resp.function_id == "F001"
        assert {d["hazardId"] for d in resp.hazard_details} == {"H001", "H002"}
        # enrichment carries the hazard name
        names = {d["hazardName"] for d in resp.hazard_details}
        assert names == {"Hazard H001", "Hazard H002"}

    async def test_dedups_hazard_ids(self, svc, seed_hazards):
        await seed_hazards("H001")
        resp = await svc.create_override(_create_payload(["H001", "H001"]))
        assert resp.hazard_ids == ["H001"]

    async def test_referencing_missing_hazard_raises_404(self, svc, seed_hazards):
        await seed_hazards("H001")   # H999 NOT seeded
        with pytest.raises(HTTPException) as exc:
            await svc.create_override(_create_payload(["H001", "H999"]))
        assert exc.value.status_code == 404
        assert "H999" in exc.value.detail


# =============================================================================
# update_override — validate + merge + persist
# =============================================================================

class TestUpdateOverride:
    async def test_update_changes_hazards(self, svc, seed_hazards):
        await seed_hazards("H001", "H002", "H003")
        created = await svc.create_override(_create_payload(["H001", "H002"]))

        updated = await svc.update_override(
            created.id, HazardMappingUpdate(hazard_ids=["H001", "H003"]),
        )
        assert set(updated.hazard_ids) == {"H001", "H003"}

    async def test_update_missing_mapping_raises_404(self, svc):
        with pytest.raises(HTTPException) as exc:
            await svc.update_override("507f1f77bcf86cd799439011", HazardMappingUpdate(hazard_ids=[]))
        assert exc.value.status_code == 404

    async def test_update_to_missing_hazard_raises_404(self, svc, seed_hazards):
        await seed_hazards("H001")
        created = await svc.create_override(_create_payload(["H001"]))
        with pytest.raises(HTTPException) as exc:
            await svc.update_override(created.id, HazardMappingUpdate(hazard_ids=["H999"]))
        assert exc.value.status_code == 404


# =============================================================================
# get / get_all / delete
# =============================================================================

class TestGetDelete:
    async def test_get_override(self, svc, seed_hazards):
        await seed_hazards("H001")
        await svc.create_override(_create_payload(["H001"]))
        got = await svc.get_override(STUDY, "F001", "GW001")
        assert got.function_id == "F001"

    async def test_get_override_missing_raises_404(self, svc):
        with pytest.raises(HTTPException) as exc:
            await svc.get_override(STUDY, "NOPE", "NOPE")
        assert exc.value.status_code == 404

    async def test_get_all_overrides(self, svc, seed_hazards):
        await seed_hazards("H001", "H002")
        await svc.create_override(_create_payload(["H001"], function_id="F001"))
        await svc.create_override(_create_payload(["H002"], function_id="F002"))
        all_ = await svc.get_all_overrides(STUDY)
        assert len(all_) == 2

    async def test_delete_override(self, svc, seed_hazards):
        await seed_hazards("H001")
        await svc.create_override(_create_payload(["H001"]))
        result = await svc.delete_override(STUDY, "F001", "GW001")
        assert "deleted" in result["message"].lower()
        with pytest.raises(HTTPException):
            await svc.get_override(STUDY, "F001", "GW001")

    async def test_delete_missing_raises_404(self, svc):
        with pytest.raises(HTTPException) as exc:
            await svc.delete_override(STUDY, "NOPE", "NOPE")
        assert exc.value.status_code == 404


# =============================================================================
# add_comment
# =============================================================================

class TestAddComment:
    async def test_add_comment(self, svc, seed_hazards):
        await seed_hazards("H001")
        created = await svc.create_override(_create_payload(["H001"]))
        resp = await svc.add_comment(
            created.id,
            AddCommentRequest(user_id="u1", user_name="Alice", text="Looks right"),
        )
        assert len(resp.comments) == 1
        assert resp.comments[0].text == "Looks right"

    async def test_add_comment_missing_mapping_raises_404(self, svc):
        with pytest.raises(HTTPException) as exc:
            await svc.add_comment(
                "507f1f77bcf86cd799439011",
                AddCommentRequest(user_id="u1", user_name="Alice", text="x"),
            )
        assert exc.value.status_code == 404


# =============================================================================
# _to_response enrichment — skips since-deleted hazards
# =============================================================================

class TestEnrichmentSkipsDeleted:
    async def test_deleted_hazard_skipped_in_details(self, svc, seed_hazards, test_db):
        await seed_hazards("H001", "H002")
        created = await svc.create_override(_create_payload(["H001", "H002"]))

        # Delete H002 from the study directly (simulating a later hazard removal
        # that didn't prune this mapping's hazard_ids).
        await test_db.hazop_hazards.delete_one({"hazard_id": "H002", "hazop_study_id": STUDY})

        # Re-fetch the override — enrichment should include H001, skip the gone H002.
        got = await svc.get_override(STUDY, "F001", "GW001")
        detail_ids = {d["hazardId"] for d in got.hazard_details}
        assert detail_ids == {"H001"}   # H002 skipped, not crashing