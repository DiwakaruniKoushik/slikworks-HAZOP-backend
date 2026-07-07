# tests/integration/test_hazard_mapping_routes.py
"""
Route-level tests for hazard_mapping.py — full FastAPI stack via `client`
(authenticated identity injected; Docker + testcontainer).

Notes:
  • POST /override has NO auth dep (only get_db) — matches the security finding.
    The other mutating routes depend on verify_supabase_token, which the client
    fixture overrides to a valid user.
  • create_override calls _validate_hazards, so referenced hazards must exist in
    the study — seeded directly via test_db before each create.
  • Mutations fire the webhook -> stubbed to a no-op.
Positive paths only; auth/role angle is the security tier.
"""

import pytest
import pytest_asyncio
from datetime import datetime


@pytest.fixture(autouse=True)
def _stub_webhook(monkeypatch):
    async def _noop(*a, **k):
        return None
    import app.api.v1.hazard_mapping as hm_routes
    monkeypatch.setattr(hm_routes, "trigger_hazop_update_webhook", _noop)


@pytest_asyncio.fixture
async def seed_hazards(test_db):
    """Insert hazards into the study so _validate_hazards passes on create."""
    async def _seed(*hazard_ids: str):
        now = datetime.utcnow()
        for i, hid in enumerate(hazard_ids):
            await test_db.hazop_hazards.insert_one({
                "hazard_id": hid, "name": f"Hazard {hid}",
                "project_id": "proj1", "hazop_study_id": "study1",
                "upload_method": "manual", "order": i,
                "created_at": now, "updated_at": now,
            })
    return _seed


def _create_body(hazard_ids, function_id="F001", guideword_id="GW001"):
    return {
        "project_id": "proj1", "hazop_study_id": "study1",
        "function_id": function_id, "guideword_id": guideword_id,
        "hazard_ids": hazard_ids, "created_by": "user@example.com",
    }


# =============================================================================
# POST /override  (create)
# =============================================================================

class TestCreateOverride:
    async def test_create_returns_201(self, client, seed_hazards):
        await seed_hazards("H001", "H002")
        r = await client.post("/api/v1/hazard-mapping/override", json=_create_body(["H001", "H002"]))
        assert r.status_code == 201
        body = r.json()
        assert body["functionId"] == "F001"
        assert set(body["hazardIds"]) == {"H001", "H002"}

    async def test_create_referencing_missing_hazard_404(self, client, seed_hazards):
        await seed_hazards("H001")   # H999 not seeded
        r = await client.post("/api/v1/hazard-mapping/override", json=_create_body(["H001", "H999"]))
        assert r.status_code == 404


# =============================================================================
# GET /override/... and /overrides/{study}
# =============================================================================

class TestGetOverrides:
    async def test_get_single_override(self, client, seed_hazards):
        await seed_hazards("H001")
        await client.post("/api/v1/hazard-mapping/override", json=_create_body(["H001"]))

        r = await client.get("/api/v1/hazard-mapping/override/study1/F001/GW001")
        assert r.status_code == 200
        assert r.json()["functionId"] == "F001"

    async def test_get_single_missing_404(self, client):
        r = await client.get("/api/v1/hazard-mapping/override/study1/NOPE/NOPE")
        assert r.status_code == 404

    async def test_get_all_overrides(self, client, seed_hazards):
        await seed_hazards("H001", "H002")
        await client.post("/api/v1/hazard-mapping/override", json=_create_body(["H001"], function_id="F001"))
        await client.post("/api/v1/hazard-mapping/override", json=_create_body(["H002"], function_id="F002"))

        r = await client.get("/api/v1/hazard-mapping/overrides/study1")
        assert r.status_code == 200
        assert len(r.json()) == 2


# =============================================================================
# PATCH /override/{id}  and  /override/{id}/status
# =============================================================================

class TestUpdateOverride:
    async def _create(self, client, seed_hazards, hazard_ids=("H001",)):
        await seed_hazards(*hazard_ids)
        r = await client.post("/api/v1/hazard-mapping/override", json=_create_body(list(hazard_ids)))
        return r.json()["id"]

    async def test_patch_updates_hazards(self, client, seed_hazards):
        await seed_hazards("H001", "H002")
        r = await client.post("/api/v1/hazard-mapping/override", json=_create_body(["H001"]))
        mapping_id = r.json()["id"]

        upd = await client.patch(
            f"/api/v1/hazard-mapping/override/{mapping_id}",
            json={"hazard_ids": ["H001", "H002"]},
        )
        assert upd.status_code == 200
        assert set(upd.json()["hazardIds"]) == {"H001", "H002"}

    async def test_patch_status(self, client, seed_hazards):
        mapping_id = await self._create(client, seed_hazards)
        r = await client.patch(
            f"/api/v1/hazard-mapping/override/{mapping_id}/status",
            params={"status_value": "completed"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "completed"

    async def test_patch_status_missing_404(self, client):
        r = await client.patch(
            "/api/v1/hazard-mapping/override/507f1f77bcf86cd799439011/status",
            params={"status_value": "completed"},
        )
        assert r.status_code == 404


# =============================================================================
# DELETE /override/...
# =============================================================================

class TestDeleteOverride:
    async def test_delete(self, client, seed_hazards):
        await seed_hazards("H001")
        await client.post("/api/v1/hazard-mapping/override", json=_create_body(["H001"]))

        r = await client.delete("/api/v1/hazard-mapping/override/study1/F001/GW001")
        assert r.status_code == 200

        got = await client.get("/api/v1/hazard-mapping/override/study1/F001/GW001")
        assert got.status_code == 404

    async def test_delete_missing_404(self, client):
        r = await client.delete("/api/v1/hazard-mapping/override/study1/NOPE/NOPE")
        assert r.status_code == 404


# =============================================================================
# Comments
# =============================================================================

class TestComments:
    async def test_add_and_get_comment(self, client, seed_hazards):
        await seed_hazards("H001")
        created = await client.post("/api/v1/hazard-mapping/override", json=_create_body(["H001"]))
        mapping_id = created.json()["id"]

        add = await client.post(
            f"/api/v1/hazard-mapping/override/{mapping_id}/comments",
            json={"user_id": "u1", "user_name": "Alice", "text": "Looks right"},
        )
        assert add.status_code == 200

        got = await client.get(f"/api/v1/hazard-mapping/override/{mapping_id}/comments")
        assert got.status_code == 200
        comments = got.json()
        assert len(comments) == 1
        assert comments[0]["text"] == "Looks right"

    async def test_comment_on_missing_mapping_404(self, client):
        r = await client.post(
            "/api/v1/hazard-mapping/override/507f1f77bcf86cd799439011/comments",
            json={"user_id": "u1", "user_name": "Alice", "text": "x"},
        )
        assert r.status_code == 404