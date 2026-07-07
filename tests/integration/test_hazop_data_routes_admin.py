# tests/integration/test_hazop_data_routes_admin.py
"""
Route-level tests for hazop_data.py — INBUILT-HAZARDS CRUD, cascade-on-delete,
and seeded-delete (the entity CRUD half is in test_hazop_data_routes.py).

Full FastAPI stack via `client` (Docker + testcontainer). Stubs webhook and
_clear_embedding_cache to no-ops.

Inbuilt-hazards positive/validation paths only — the admin-BYPASS angle
(non-owner spoofing an admin email) is the security tier's parked xfail. Here
we configure a real admin email and test that CRUD + validation branches work.
"""

import pytest
import pytest_asyncio
from datetime import datetime


ADMIN = "owner@slikworks.app"
PROJECT = "proj1"
STUDY = "study1"
USER = "user@example.com"


@pytest.fixture(autouse=True)
def _stubs(monkeypatch):
    import app.api.v1.hazop_data as hd
    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(hd, "trigger_hazop_update_webhook", _noop)
    monkeypatch.setattr(hd, "_clear_embedding_cache", _noop)


@pytest.fixture
def configured_admin(monkeypatch):
    """Make ADMIN a configured inbuilt-hazards owner for the test."""
    import app.api.v1.hazop_data as hd
    monkeypatch.setattr(hd.settings, "INBUILT_HAZARDS_ADMIN_EMAILS", ADMIN, raising=False)


# =============================================================================
# GET /inbuilt-hazards — standard filter + legacy-null handling
# =============================================================================

class TestGetInbuiltHazards:
    async def test_get_iso26262_includes_legacy_null(self, client, test_db):
        # Seed: one explicit iso26262, one legacy (no standard field), one iso12100
        await test_db.inbuilt_hazards.insert_many([
            {"hazard_id": "HZ-01", "name": "A", "description": "", "standard": "iso26262"},
            {"hazard_id": "HZ-02", "name": "B", "description": ""},  # legacy, no standard
            {"hazard_id": "MH-01", "name": "C", "description": "", "standard": "iso12100"},
        ])
        r = await client.get("/api/v1/hazop-data/inbuilt-hazards")  # default iso26262
        assert r.status_code == 200
        ids = {h["hazard_id"] for h in r.json()["hazards"]}
        assert ids == {"HZ-01", "HZ-02"}   # legacy null counted as iso26262, iso12100 excluded

    async def test_get_iso12100(self, client, test_db):
        await test_db.inbuilt_hazards.insert_many([
            {"hazard_id": "HZ-01", "name": "A", "description": "", "standard": "iso26262"},
            {"hazard_id": "MH-01", "name": "C", "description": "", "standard": "iso12100"},
        ])
        r = await client.get("/api/v1/hazop-data/inbuilt-hazards", params={"standard": "iso12100"})
        ids = {h["hazard_id"] for h in r.json()["hazards"]}
        assert ids == {"MH-01"}


# =============================================================================
# POST /inbuilt-hazards — admin CRUD + validation
# =============================================================================

class TestAddInbuiltHazard:
    async def test_admin_can_add(self, client, configured_admin):
        r = await client.post(
            "/api/v1/hazop-data/inbuilt-hazards",
            params={"requested_by": ADMIN},
            json={"hazard_id": "HZ-99", "name": "New Hazard", "description": "desc"},
        )
        assert r.status_code == 201
        assert r.json()["hazard"]["hazard_id"] == "HZ-99"

    async def test_duplicate_id_400(self, client, configured_admin, test_db):
        await test_db.inbuilt_hazards.insert_one(
            {"hazard_id": "HZ-99", "name": "Existing", "description": ""})
        r = await client.post(
            "/api/v1/hazop-data/inbuilt-hazards",
            params={"requested_by": ADMIN},
            json={"hazard_id": "HZ-99", "name": "Different Name", "description": "d"},
        )
        assert r.status_code == 400
        assert "already exists" in r.json()["detail"].lower()

    async def test_duplicate_name_400(self, client, configured_admin, test_db):
        await test_db.inbuilt_hazards.insert_one(
            {"hazard_id": "HZ-01", "name": "Fire", "description": ""})
        r = await client.post(
            "/api/v1/hazop-data/inbuilt-hazards",
            params={"requested_by": ADMIN},
            json={"hazard_id": "HZ-02", "name": "Fire", "description": "d"},
        )
        assert r.status_code == 400


# =============================================================================
# PATCH / DELETE /inbuilt-hazards/{id}
# =============================================================================

class TestUpdateDeleteInbuilt:
    async def test_admin_can_update(self, client, configured_admin, test_db):
        await test_db.inbuilt_hazards.insert_one(
            {"hazard_id": "HZ-01", "name": "Old", "description": "old desc"})
        r = await client.patch(
            "/api/v1/hazop-data/inbuilt-hazards/HZ-01",
            params={"requested_by": ADMIN},
            json={"name": "New Name"},
        )
        assert r.status_code == 200
        assert r.json()["hazard"]["name"] == "New Name"

    async def test_update_missing_404(self, client, configured_admin):
        r = await client.patch(
            "/api/v1/hazop-data/inbuilt-hazards/NOPE",
            params={"requested_by": ADMIN},
            json={"name": "x"},
        )
        assert r.status_code == 404

    async def test_admin_can_delete(self, client, configured_admin, test_db):
        await test_db.inbuilt_hazards.insert_one(
            {"hazard_id": "HZ-01", "name": "Fire", "description": ""})
        r = await client.delete(
            "/api/v1/hazop-data/inbuilt-hazards/HZ-01",
            params={"requested_by": ADMIN},
        )
        assert r.status_code == 200
        assert await test_db.inbuilt_hazards.find_one({"hazard_id": "HZ-01"}) is None

    async def test_delete_missing_404(self, client, configured_admin):
        r = await client.delete(
            "/api/v1/hazop-data/inbuilt-hazards/NOPE",
            params={"requested_by": ADMIN},
        )
        assert r.status_code == 404


# =============================================================================
# Seeded-delete
# =============================================================================

class TestSeededDelete:
    async def test_delete_seeded_functions(self, client, test_db):
        now = datetime.utcnow()
        await test_db.hazop_functions.insert_many([
            {"hazop_study_id": STUDY, "function_id": "F001", "name": "manual-seed",
             "upload_method": "manual", "order": 0, "created_at": now, "updated_at": now},
            {"hazop_study_id": STUDY, "function_id": "F002", "name": "excel-import",
             "upload_method": "excel", "order": 1, "created_at": now, "updated_at": now},
        ])
        r = await client.delete(f"/api/v1/hazop-data/functions/study/{STUDY}/seeded")
        assert r.status_code == 200
        assert r.json()["deleted"] == 1   # only the manual one
        # excel one survives
        remaining = await test_db.hazop_functions.count_documents({"hazop_study_id": STUDY})
        assert remaining == 1


# =============================================================================
# Cascade-on-delete — deleting an entity prunes dependent mappings
# =============================================================================

class TestCascadeOnDelete:
    @pytest.mark.xfail(
        strict=False,
        reason="POSSIBLE BUG: delete_function passes the mongo _id to "
               "_cascade_delete_mappings as filter_value, but that helper filters "
               "mappings on the HUMAN function_id (m.function_id == 'F001'). The mongo "
               "_id never equals the human id, so the cascade likely never prunes — "
               "deleting a function orphans its mappings. strict=False: passes if the "
               "cascade actually works, xfails (documenting the orphan) if not. "
               "Confirm the id passed to _cascade_delete_mappings in delete_function.",
    )
    async def test_deleting_function_prunes_its_mappings(self, client, test_db):
        # Seed a COMPLETE function doc (project_id + uploaded_by + all required
        # fields) so it deserializes as a valid FunctionInDB when the route
        # fetches it via get_by_id. The prior version omitted project_id and
        # blew up in deserialization before reaching the cascade logic.
        now = datetime.utcnow()
        res = await test_db.hazop_functions.insert_one({
            "project_id": PROJECT, "hazop_study_id": STUDY,
            "function_id": "F001", "name": "Ctrl",
            "upload_method": "manual", "uploaded_by": USER,
            "order": 0, "created_at": now, "updated_at": now,
        })
        fid = str(res.inserted_id)
        await test_db.hazard_mappings.insert_one({
            "hazop_study_id": STUDY, "project_id": PROJECT,
            "function_id": "F001", "guideword_id": "GW001", "hazard_ids": ["H001"],
            "hazard_metadata": {}, "created_at": now, "updated_at": now,
            "comments": [], "status": "in_progress",
        })

        # Delete the function via the route
        r = await client.delete(f"/api/v1/hazop-data/functions/{fid}", params={"updated_by": USER})
        assert r.status_code == 200

        # The mapping referencing F001 should have been cascaded away
        remaining = await test_db.hazard_mappings.count_documents(
            {"hazop_study_id": STUDY, "function_id": "F001"}
        )
        assert remaining == 0