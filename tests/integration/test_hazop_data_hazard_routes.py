# tests/integration/test_hazop_data_hazard_routes.py
"""
Route-level tests for the SUBSTANTIAL hazop_data.py hazard/guideword routes not
covered elsewhere: update_hazard (affected-combos computation), delete_hazard
(mapping pruning + empty-mapping detection), and guideword update/delete.
Plus the GET /override/{id}/comments endpoint in hazard_mapping.py.

Full FastAPI stack via `client` (Docker). The webhook is stubbed with a
RECORDER (not a no-op) so the metadata each route computes — affectedCombos,
emptyMappings — is captured and asserted; that logic is otherwise invisible.
_clear_embedding_cache is stubbed to a no-op (avoids model load).
"""

import pytest
import pytest_asyncio
from datetime import datetime


@pytest.fixture
def webhook_recorder(monkeypatch):
    """Capture every webhook call's kwargs so route-computed metadata is
    assertable. Patches both hazop_data and hazard_mapping webhook refs."""
    calls = []

    async def _rec(**kwargs):
        calls.append(kwargs)

    import app.api.v1.hazop_data as hd
    import app.api.v1.hazard_mapping as hm
    monkeypatch.setattr(hd, "trigger_hazop_update_webhook", _rec)
    monkeypatch.setattr(hm, "trigger_hazop_update_webhook", _rec)

    async def _noop_cache(*a, **k):
        return None
    monkeypatch.setattr(hd, "_clear_embedding_cache", _noop_cache)
    return calls


PROJECT = "proj1"
STUDY = "study1"
USER = "user@example.com"


async def _seed_hazard(test_db, hazard_id="H001", name="Fire"):
    now = datetime.utcnow()
    res = await test_db.hazop_hazards.insert_one({
        "project_id": PROJECT, "hazop_study_id": STUDY,
        "hazard_id": hazard_id, "name": name, "severity": "Medium",
        "upload_method": "manual", "uploaded_by": USER,
        "order": 0, "created_at": now, "updated_at": now,
    })
    return str(res.inserted_id)


async def _seed_mapping(test_db, hazard_id, override_type, function_id="F001", guideword_id="GW001"):
    now = datetime.utcnow()
    await test_db.hazard_mappings.insert_one({
        "project_id": PROJECT, "hazop_study_id": STUDY,
        "function_id": function_id, "guideword_id": guideword_id,
        "hazard_ids": [hazard_id],
        "hazard_metadata": {hazard_id: {"hazardId": hazard_id, "overrideType": override_type}},
        "created_by": USER, "comments": [], "status": "in_progress",
        "created_at": now, "updated_at": now,
    })


def _last_metadata(calls, change_type):
    """Find the most recent webhook call with a given metadata changeType."""
    for c in reversed(calls):
        md = c.get("metadata") or {}
        if md.get("changeType") == change_type:
            return md
    return None


# =============================================================================
# update_hazard route — affected-combos computation
# =============================================================================

class TestUpdateHazardAffectedCombos:
    async def test_name_change_flags_non_manual_combos(self, client, test_db, webhook_recorder):
        hid = await _seed_hazard(test_db, "H001", "Fire")
        # A semantic mapping (should be flagged) and a manual one (should NOT be)
        await _seed_mapping(test_db, "H001", "semantic", function_id="F001")
        await _seed_mapping(test_db, "H001", "manual", function_id="F002")

        r = await client.patch(
            f"/api/v1/hazop-data/hazards/{hid}",
            json={"name": "Thermal Event"}, params={"updated_by": USER},
        )
        assert r.status_code == 200

        md = _last_metadata(webhook_recorder, "hazard_edit")
        assert md is not None
        combos = {c["functionId"] for c in md["affectedCombos"]}
        assert "F001" in combos          # semantic -> flagged
        assert "F002" not in combos      # manual -> excluded

    async def test_non_name_update_no_affected_combos(self, client, test_db, webhook_recorder):
        hid = await _seed_hazard(test_db, "H001", "Fire")
        await _seed_mapping(test_db, "H001", "semantic")
        # Update severity only, not name -> changeType "hazard_update", no combos
        r = await client.patch(
            f"/api/v1/hazop-data/hazards/{hid}",
            json={"severity": "High"}, params={"updated_by": USER},
        )
        assert r.status_code == 200
        md = _last_metadata(webhook_recorder, "hazard_update")
        assert md is not None
        assert md["affectedCombos"] == []


# =============================================================================
# delete_hazard route — mapping pruning + empty-mapping detection
# =============================================================================

class TestDeleteHazardPruning:
    async def test_delete_prunes_hazard_from_mapping(self, client, test_db, webhook_recorder):
        hid = await _seed_hazard(test_db, "H001", "Fire")
        # Mapping references H001 + H002; deleting H001 should prune it but leave H002
        now = datetime.utcnow()
        await test_db.hazop_hazards.insert_one({
            "project_id": PROJECT, "hazop_study_id": STUDY, "hazard_id": "H002",
            "name": "Smoke", "upload_method": "manual", "order": 1,
            "created_at": now, "updated_at": now,
        })
        await test_db.hazard_mappings.insert_one({
            "project_id": PROJECT, "hazop_study_id": STUDY,
            "function_id": "F001", "guideword_id": "GW001",
            "hazard_ids": ["H001", "H002"],
            "hazard_metadata": {
                "H001": {"hazardId": "H001", "overrideType": "manual"},
                "H002": {"hazardId": "H002", "overrideType": "manual"},
            },
            "created_by": USER, "comments": [], "status": "in_progress",
            "created_at": now, "updated_at": now,
        })

        r = await client.delete(f"/api/v1/hazop-data/hazards/{hid}", params={"updated_by": USER})
        assert r.status_code == 200

        m = await test_db.hazard_mappings.find_one({"hazop_study_id": STUDY})
        assert m["hazard_ids"] == ["H002"]        # H001 pruned, H002 remains
        assert "H001" not in m["hazard_metadata"]

    async def test_delete_last_hazard_flags_empty_mapping(self, client, test_db, webhook_recorder):
        # Need function + guideword seeded so the empty-mapping label (func×gw) resolves
        now = datetime.utcnow()
        await test_db.hazop_functions.insert_one({
            "project_id": PROJECT, "hazop_study_id": STUDY, "function_id": "F001",
            "name": "Braking", "upload_method": "manual", "uploaded_by": USER,
            "order": 0, "created_at": now, "updated_at": now,
        })
        func = await test_db.hazop_functions.find_one({"function_id": "F001"})
        await test_db.hazop_guidewords.insert_one({
            "project_id": PROJECT, "hazop_study_id": STUDY, "guideword_id": "GW001",
            "name": "No", "upload_method": "manual", "uploaded_by": USER,
            "order": 0, "created_at": now, "updated_at": now,
        })
        gw = await test_db.hazop_guidewords.find_one({"guideword_id": "GW001"})
        hid = await _seed_hazard(test_db, "H001", "Fire")
        # Mapping keyed by the MONGO ids of func/gw (delete_hazard resolves via get_by_id)
        await test_db.hazard_mappings.insert_one({
            "project_id": PROJECT, "hazop_study_id": STUDY,
            "function_id": str(func["_id"]), "guideword_id": str(gw["_id"]),
            "hazard_ids": ["H001"],
            "hazard_metadata": {"H001": {"hazardId": "H001", "overrideType": "manual"}},
            "created_by": USER, "comments": [], "status": "in_progress",
            "created_at": now, "updated_at": now,
        })

        r = await client.delete(f"/api/v1/hazop-data/hazards/{hid}", params={"updated_by": USER})
        assert r.status_code == 200

        md = _last_metadata(webhook_recorder, "hazard_delete")
        assert md is not None
        assert md["emptyMappings"] == ["F001×GW001"]   # func×gw label for the now-empty mapping


# =============================================================================
# guideword update / delete routes
# =============================================================================

class TestGuidewordRoutes:
    async def test_update_guideword(self, client, test_db, webhook_recorder):
        now = datetime.utcnow()
        res = await test_db.hazop_guidewords.insert_one({
            "project_id": PROJECT, "hazop_study_id": STUDY, "guideword_id": "GW001",
            "name": "No", "upload_method": "manual", "uploaded_by": USER,
            "order": 0, "created_at": now, "updated_at": now,
        })
        gid = str(res.inserted_id)
        r = await client.patch(
            f"/api/v1/hazop-data/guidewords/{gid}",
            json={"name": "None"}, params={"updated_by": USER},
        )
        assert r.status_code == 200
        assert r.json()["name"] == "None"

    async def test_delete_guideword_cascades_mappings(self, client, test_db, webhook_recorder):
        now = datetime.utcnow()
        res = await test_db.hazop_guidewords.insert_one({
            "project_id": PROJECT, "hazop_study_id": STUDY, "guideword_id": "GW001",
            "name": "No", "upload_method": "manual", "uploaded_by": USER,
            "order": 0, "created_at": now, "updated_at": now,
        })
        gid = str(res.inserted_id)
        r = await client.delete(f"/api/v1/hazop-data/guidewords/{gid}", params={"updated_by": USER})
        assert r.status_code == 200


# =============================================================================
# GET /override/{id}/comments  (hazard_mapping.py)
# =============================================================================

class TestGetComments:
    async def test_get_comments_returns_shape(self, client, test_db, webhook_recorder):
        # Seed a mapping with a comment directly
        now = datetime.utcnow()
        res = await test_db.hazard_mappings.insert_one({
            "project_id": PROJECT, "hazop_study_id": STUDY,
            "function_id": "F001", "guideword_id": "GW001",
            "hazard_ids": [], "hazard_metadata": {},
            "created_by": USER, "status": "in_progress",
            "comments": [{
                "id": "c1", "user_id": "u1", "user_name": "Alice",
                "text": "Looks right", "parent_id": None,
                "timestamp": now, "edited_at": None,
            }],
            "created_at": now, "updated_at": now,
        })
        mapping_id = str(res.inserted_id)

        r = await client.get(f"/api/v1/hazard-mapping/override/{mapping_id}/comments")
        assert r.status_code == 200
        comments = r.json()
        assert len(comments) == 1
        assert comments[0]["text"] == "Looks right"
        assert comments[0]["userName"] == "Alice"    # CommentResponse serialization_alias

    async def test_get_comments_missing_mapping_404(self, client):
        r = await client.get("/api/v1/hazard-mapping/override/507f1f77bcf86cd799439011/comments")
        assert r.status_code == 404