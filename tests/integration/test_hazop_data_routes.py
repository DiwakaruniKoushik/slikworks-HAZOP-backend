# tests/integration/test_hazop_data_routes.py
"""
Route-level tests for hazop_data.py — ENTITY CRUD half (functions, guidewords,
hazards via manual/excel/image; get/update/delete). Inbuilt-hazards + cascade-
on-delete + seeded-delete are in a separate file (4b).

Full FastAPI stack via `client` (Docker + testcontainer). Stubs:
  • trigger_hazop_update_webhook -> no-op
  • _clear_embedding_cache       -> no-op (it constructs the model otherwise)
  • ImageProcessor.process_image -> canned rows (no real Claude Vision call)

Positive paths + validation failures; auth/role is the security tier.
"""

import io

import pandas as pd
import pytest
import pytest_asyncio


@pytest.fixture(autouse=True)
def _stubs(monkeypatch):
    import app.api.v1.hazop_data as hd

    async def _noop_webhook(*a, **k):
        return None
    monkeypatch.setattr(hd, "trigger_hazop_update_webhook", _noop_webhook)

    async def _noop_clear_cache(*a, **k):
        return None
    monkeypatch.setattr(hd, "_clear_embedding_cache", _noop_clear_cache)


@pytest.fixture
def stub_image(monkeypatch):
    """Stub ImageProcessor.process_image to return canned rows for the given
    data_type, so image-upload routes are tested without Claude Vision."""
    from app.services.upload_processors import ImageProcessor

    async def _fake_process_image(self, image_b64, media_type, data_type, hazop_study_id):
        id_field = {"functions": "function_id", "guidewords": "guideword_id",
                    "hazards": "hazard_id"}[data_type]
        return [{
            "hazop_study_id": hazop_study_id,
            id_field: "X001", "name": "From Image", "order": 1,
        }]
    monkeypatch.setattr(ImageProcessor, "process_image", _fake_process_image)


def _xlsx(rows, columns) -> bytes:
    buf = io.BytesIO()
    pd.DataFrame(rows, columns=columns).to_excel(buf, index=False, engine="openpyxl")
    return buf.getvalue()


PROJECT = "proj1"
STUDY = "study1"
USER = "user@example.com"


# =============================================================================
# FUNCTIONS — manual / excel / image create
# =============================================================================

class TestFunctionsCreate:
    async def test_manual_create(self, client):
        r = await client.post("/api/v1/hazop-data/functions/manual", json={
            "projectId": PROJECT, "hazopStudyId": STUDY, "uploadedBy": USER,
            "functions": [{"functionId": "F001", "name": "Control Speed"}],
        })
        assert r.status_code == 200
        body = r.json()
        assert body["count"] == 1
        assert body["dataType"] == "functions"

    async def test_excel_create(self, client):
        data = _xlsx([["F001", "Control Speed"]], ["Function ID", "Function Name"])
        files = {"file": ("f.xlsx", data,
                          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        form = {"project_id": PROJECT, "hazop_study_id": STUDY, "uploaded_by": USER}
        r = await client.post("/api/v1/hazop-data/functions/excel", files=files, data=form)
        assert r.status_code == 200
        assert r.json()["count"] == 1

    async def test_excel_missing_column_400(self, client):
        data = _xlsx([["F001"]], ["Function ID"])   # no name column
        files = {"file": ("f.xlsx", data,
                          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        form = {"project_id": PROJECT, "hazop_study_id": STUDY, "uploaded_by": USER}
        r = await client.post("/api/v1/hazop-data/functions/excel", files=files, data=form)
        assert r.status_code == 400

    async def test_image_create(self, client, stub_image):
        files = {"file": ("f.png", b"fake-bytes", "image/png")}
        form = {"project_id": PROJECT, "hazop_study_id": STUDY, "uploaded_by": USER}
        r = await client.post("/api/v1/hazop-data/functions/image", files=files, data=form)
        assert r.status_code == 200
        assert r.json()["count"] == 1


# =============================================================================
# FUNCTIONS — get / update / delete
# =============================================================================

class TestFunctionsCrud:
    async def _create(self, client, function_id="F001", name="Ctrl"):
        await client.post("/api/v1/hazop-data/functions/manual", json={
            "projectId": PROJECT, "hazopStudyId": STUDY, "uploadedBy": USER,
            "functions": [{"functionId": function_id, "name": name}],
        })
        listed = await client.get(f"/api/v1/hazop-data/functions/study/{STUDY}")
        return listed.json()[0]["id"]

    async def test_get_by_study(self, client):
        await self._create(client)
        r = await client.get(f"/api/v1/hazop-data/functions/study/{STUDY}")
        assert r.status_code == 200
        assert len(r.json()) == 1

    async def test_get_single(self, client):
        fid = await self._create(client)
        r = await client.get(f"/api/v1/hazop-data/functions/{fid}")
        assert r.status_code == 200
        assert r.json()["functionId"] == "F001"

    async def test_get_single_missing_404(self, client):
        r = await client.get("/api/v1/hazop-data/functions/507f1f77bcf86cd799439011")
        assert r.status_code == 404

    async def test_update(self, client):
        fid = await self._create(client)
        r = await client.patch(
            f"/api/v1/hazop-data/functions/{fid}",
            json={"name": "Renamed"}, params={"updated_by": USER},
        )
        assert r.status_code == 200
        assert r.json()["name"] == "Renamed"

    async def test_delete(self, client):
        fid = await self._create(client)
        r = await client.delete(f"/api/v1/hazop-data/functions/{fid}", params={"updated_by": USER})
        assert r.status_code == 200
        gone = await client.get(f"/api/v1/hazop-data/functions/study/{STUDY}")
        assert gone.json() == []


# =============================================================================
# GUIDEWORDS — representative coverage (shares the code path)
# =============================================================================

class TestGuidewords:
    async def test_manual_create(self, client):
        r = await client.post("/api/v1/hazop-data/guidewords/manual", json={
            "projectId": PROJECT, "hazopStudyId": STUDY, "uploadedBy": USER,
            "guidewords": [{"guidewordId": "GW001", "name": "No"}],
        })
        assert r.status_code == 200
        assert r.json()["dataType"] == "guidewords"

    async def test_get_and_delete(self, client):
        await client.post("/api/v1/hazop-data/guidewords/manual", json={
            "projectId": PROJECT, "hazopStudyId": STUDY, "uploadedBy": USER,
            "guidewords": [{"guidewordId": "GW001", "name": "No"}],
        })
        listed = await client.get(f"/api/v1/hazop-data/guidewords/study/{STUDY}")
        gid = listed.json()[0]["id"]
        r = await client.delete(f"/api/v1/hazop-data/guidewords/{gid}", params={"updated_by": USER})
        assert r.status_code == 200


# =============================================================================
# HAZARDS — representative coverage (+ severity field)
# =============================================================================

class TestHazards:
    async def test_manual_create_with_severity(self, client):
        r = await client.post("/api/v1/hazop-data/hazards/manual", json={
            "projectId": PROJECT, "hazopStudyId": STUDY, "uploadedBy": USER,
            "hazards": [{"hazardId": "H001", "name": "Fire", "severity": "High"}],
        })
        assert r.status_code == 200
        assert r.json()["dataType"] == "hazards"

    async def test_get_single(self, client):
        await client.post("/api/v1/hazop-data/hazards/manual", json={
            "projectId": PROJECT, "hazopStudyId": STUDY, "uploadedBy": USER,
            "hazards": [{"hazardId": "H001", "name": "Fire"}],
        })
        listed = await client.get(f"/api/v1/hazop-data/hazards/study/{STUDY}")
        hid = listed.json()[0]["id"]
        r = await client.get(f"/api/v1/hazop-data/hazards/{hid}")
        assert r.status_code == 200
        assert r.json()["hazardId"] == "H001"