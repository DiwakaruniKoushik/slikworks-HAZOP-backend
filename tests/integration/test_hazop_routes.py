# tests/integration/test_hazop_routes.py
"""
Route-level tests for hazop.py (study CRUD) — full FastAPI stack via `client`.

Real logic pinned:
  • create checks project exists (404 if not) -> seed a project first
  • list filters to origin manual/absent (excludes requirements-origin studies)
  • get_hazop_study assembles the full study AND prunes duplicate diagrams
    (keeps only the most recent) — a mutating side effect inside a GET
  • delete cascades across functions/guidewords/hazards/architecture/mappings

CASCADE COLLECTION-NAME CHECK: delete_hazop_study deletes from
db.hazop_architecture and db.hazop_hazard_mappings, but the rest of the app
writes architecture to `architectures` and mappings to `hazard_mappings`. The
cascade test seeds the collections the app ACTUALLY uses; if the cascade misses
them, that's a real bug (documented as xfail).

Webhook stubbed. Positive paths; auth/role is the security tier.
"""

import pytest
import pytest_asyncio
from datetime import datetime
from bson import ObjectId


@pytest.fixture(autouse=True)
def _stub_webhook(monkeypatch):
    async def _noop(*a, **k):
        return None
    import app.api.v1.hazop as hazop_routes
    monkeypatch.setattr(hazop_routes, "trigger_hazop_update_webhook", _noop)


@pytest_asyncio.fixture
async def project_id(test_db, make_identity):
    """Seed a project so create/list route project-existence checks pass."""
    res = await test_db.projects.insert_one({
        "name": "Test Project",
        "userId": ObjectId(),
        "members": [],
    })
    return str(res.inserted_id)


async def _create_study(client, project_id, name="Study A", origin=None):
    body = {"name": name}
    if origin is not None:
        body["origin"] = origin
    r = await client.post(f"/api/v1/projects/{project_id}/hazop", json=body)
    return r


# =============================================================================
# create
# =============================================================================

class TestCreateStudy:
    async def test_create_returns_study(self, client, project_id):
        r = await _create_study(client, project_id, name="My Study")
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "My Study"
        assert body["projectId"] == project_id
        assert body["status"] == "draft"

    async def test_create_on_missing_project_404(self, client):
        r = await client.post(
            f"/api/v1/projects/{ObjectId()}/hazop", json={"name": "x"}
        )
        assert r.status_code == 404


# =============================================================================
# list — origin filter
# =============================================================================

class TestListStudies:
    async def test_list_returns_manual_studies(self, client, project_id):
        await _create_study(client, project_id, name="Manual A")
        await _create_study(client, project_id, name="Manual B")
        r = await client.get(f"/api/v1/projects/{project_id}/hazop")
        assert r.status_code == 200
        assert len(r.json()) == 2

    async def test_list_excludes_requirements_origin(self, client, project_id, test_db):
        await _create_study(client, project_id, name="Manual")
        # A requirements-origin study should be excluded from the list
        await _create_study(client, project_id, name="FromReqs", origin="requirements")
        r = await client.get(f"/api/v1/projects/{project_id}/hazop")
        names = {s["name"] for s in r.json()}
        assert "Manual" in names
        assert "FromReqs" not in names


# =============================================================================
# get — assembly + duplicate-diagram pruning
# =============================================================================

class TestGetStudy:
    async def test_get_assembles_study(self, client, project_id, test_db):
        created = (await _create_study(client, project_id)).json()
        hazop_id = created["id"]

        # Seed one function so assembly returns it
        await test_db.hazop_functions.insert_one({
            "function_id": "F001", "name": "Ctrl", "project_id": project_id,
            "hazop_study_id": hazop_id, "order": 0,
            "created_at": "2026-01-01T00:00:00", "updated_at": "2026-01-01T00:00:00",
        })

        r = await client.get(f"/api/v1/hazop/{hazop_id}")
        assert r.status_code == 200
        body = r.json()
        assert body["id"] == hazop_id
        assert len(body["dataSetup"]["functions"]) == 1

    async def test_get_prunes_duplicate_diagrams(self, client, project_id, test_db):
        created = (await _create_study(client, project_id)).json()
        hazop_id = created["id"]

        # Seed TWO architecture diagrams -> get should prune to the most recent
        now = datetime.utcnow()
        await test_db.architectures.insert_many([
            {"project_id": project_id, "hazop_study_id": hazop_id, "filename": "old.png",
             "file_type": "image/png", "file_size": 10, "uploaded_by": "u",
             "is_visible": False, "uploaded_at": "2026-01-01T00:00:00"},
            {"project_id": project_id, "hazop_study_id": hazop_id, "filename": "new.png",
             "file_type": "image/png", "file_size": 10, "uploaded_by": "u",
             "is_visible": False, "uploaded_at": "2026-06-01T00:00:00"},
        ])

        r = await client.get(f"/api/v1/hazop/{hazop_id}")
        assert r.status_code == 200
        diagrams = r.json()["architecture"]["diagrams"]
        assert len(diagrams) == 1   # pruned to one

        # confirm the DB was actually pruned (side effect persisted)
        remaining = await test_db.architectures.count_documents({"hazop_study_id": hazop_id})
        assert remaining == 1

    async def test_get_missing_404(self, client):
        r = await client.get(f"/api/v1/hazop/{ObjectId()}")
        assert r.status_code == 404


# =============================================================================
# update / rename
# =============================================================================

class TestUpdateRename:
    async def test_update_status(self, client, project_id):
        hazop_id = (await _create_study(client, project_id)).json()["id"]
        r = await client.patch(f"/api/v1/hazop/{hazop_id}", json={"status": "in_progress"})
        assert r.status_code == 200
        assert r.json()["status"] == "in_progress"

    async def test_update_missing_404(self, client):
        r = await client.patch(f"/api/v1/hazop/{ObjectId()}", json={"name": "x"})
        assert r.status_code == 404

    async def test_rename(self, client, project_id):
        hazop_id = (await _create_study(client, project_id)).json()["id"]
        r = await client.patch(f"/api/v1/hazop/{hazop_id}/rename", json={"name": "Renamed"})
        assert r.status_code == 200
        assert r.json()["name"] == "Renamed"


# =============================================================================
# delete — cascade across collections
# =============================================================================

class TestDeleteCascade:
    async def test_delete_removes_study(self, client, project_id, test_db):
        hazop_id = (await _create_study(client, project_id)).json()["id"]
        r = await client.delete(f"/api/v1/hazop/{hazop_id}")
        assert r.status_code == 200
        assert await test_db.hazop_studies.find_one({"_id": ObjectId(hazop_id)}) is None

    async def test_delete_cascades_functions_guidewords_hazards(self, client, project_id, test_db):
        hazop_id = (await _create_study(client, project_id)).json()["id"]
        now = datetime.utcnow()
        for coll in ("hazop_functions", "hazop_guidewords", "hazop_hazards"):
            await test_db[coll].insert_one({
                "hazop_study_id": hazop_id, "name": "x", "order": 0,
                "created_at": now, "updated_at": now,
            })

        await client.delete(f"/api/v1/hazop/{hazop_id}")

        for coll in ("hazop_functions", "hazop_guidewords", "hazop_hazards"):
            assert await test_db[coll].count_documents({"hazop_study_id": hazop_id}) == 0

    @pytest.mark.xfail(
        strict=False,
        reason="POSSIBLE BUG: delete_hazop_study cascades to db.hazop_architecture "
               "and db.hazop_hazard_mappings, but the app writes architecture to "
               "`architectures` and mappings to `hazard_mappings`. If so, deleting a "
               "study orphans its diagrams and mappings. This test seeds the "
               "collections the app actually uses; xfail(strict=False) so it passes "
               "if the cascade is correct and xfails (documenting the orphan) if not. "
               "Confirm collection names in delete_hazop_study.",
    )
    async def test_delete_cascades_architecture_and_mappings(self, client, project_id, test_db):
        hazop_id = (await _create_study(client, project_id)).json()["id"]
        # Seed in the collections the APP actually uses:
        await test_db.architectures.insert_one({
            "hazop_study_id": hazop_id, "project_id": project_id, "filename": "a.png",
            "file_type": "image/png", "file_size": 10, "uploaded_by": "u", "is_visible": False,
            "uploaded_at": "2026-01-01T00:00:00",
        })
        await test_db.hazard_mappings.insert_one({
            "hazop_study_id": hazop_id, "project_id": project_id,
            "function_id": "F001", "guideword_id": "GW001", "hazard_ids": [],
        })

        await client.delete(f"/api/v1/hazop/{hazop_id}")

        assert await test_db.architectures.count_documents({"hazop_study_id": hazop_id}) == 0
        assert await test_db.hazard_mappings.count_documents({"hazop_study_id": hazop_id}) == 0