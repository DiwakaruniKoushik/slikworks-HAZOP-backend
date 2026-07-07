# tests/integration/test_architecture_routes.py
"""
Route-level tests for architecture.py — through the full FastAPI stack via the
`client` fixture (authenticated identity injected; Docker + testcontainer).

Notes specific to the route tier:
  • Upload is multipart/form-data (Form fields + UploadFile), so we post via
    httpx `files=`/`data=`, not json=.
  • Routes fire trigger_hazop_update_webhook (a real httpx call to the
    collaboration backend). We monkeypatch it to a no-op so tests don't attempt
    live webhook calls.
Positive paths only — the auth/role angle is covered by the security tier.
"""

import base64

import pytest
import pytest_asyncio


@pytest.fixture(autouse=True)
def _stub_webhook(monkeypatch):
    """No-op the webhook so route mutations don't try to reach collaboration."""
    async def _noop(*a, **k):
        return None
    import app.api.v1.architecture as arch_routes
    monkeypatch.setattr(arch_routes, "trigger_hazop_update_webhook", _noop)


def _upload_files(filename="diagram.png", content=b"fake-image-bytes"):
    """Build the multipart pieces for the upload endpoint."""
    files = {"file": (filename, content, "image/png")}
    data = {
        "project_id": "proj1",
        "hazop_study_id": "study1",
        "uploaded_by": "user@example.com",
    }
    return files, data


# =============================================================================
# POST /upload
# =============================================================================

class TestUploadRoute:
    async def test_upload_returns_201_and_response(self, client):
        files, data = _upload_files(filename="arch.png")
        r = await client.post("/api/v1/architecture/upload", files=files, data=data)
        assert r.status_code == 201
        body = r.json()
        assert body["filename"] == "arch.png"
        assert body["hazopStudyId"] == "study1"     # camelCase in response
        assert "id" in body

    async def test_uploaded_arch_is_retrievable(self, client):
        files, data = _upload_files(filename="arch.png")
        up = await client.post("/api/v1/architecture/upload", files=files, data=data)
        arch_id = up.json()["id"]

        r = await client.get(f"/api/v1/architecture/{arch_id}")
        assert r.status_code == 200
        assert r.json()["id"] == arch_id


# =============================================================================
# GET /study/{id} and /study/{id}/visible
# =============================================================================

class TestGetRoutes:
    async def test_list_by_study(self, client):
        files, data = _upload_files()
        await client.post("/api/v1/architecture/upload", files=files, data=data)

        r = await client.get("/api/v1/architecture/study/study1")
        assert r.status_code == 200
        arr = r.json()
        assert len(arr) == 1
        # file_data excluded by default on the list endpoint
        assert arr[0].get("fileData") is None

    async def test_visible_none_initially(self, client):
        files, data = _upload_files()
        await client.post("/api/v1/architecture/upload", files=files, data=data)
        # uploaded with is_visible=False -> no visible arch
        r = await client.get("/api/v1/architecture/study/study1/visible")
        assert r.status_code == 200
        assert r.json() is None


# =============================================================================
# PATCH /{id}/visibility
# =============================================================================

class TestVisibilityRoute:
    async def test_toggle_visible_then_appears_as_visible(self, client):
        files, data = _upload_files()
        up = await client.post("/api/v1/architecture/upload", files=files, data=data)
        arch_id = up.json()["id"]

        r = await client.patch(
            f"/api/v1/architecture/{arch_id}/visibility",
            params={"is_visible": True},
        )
        assert r.status_code == 200
        assert r.json()["isVisible"] is True

        # now the visible endpoint returns it
        vis = await client.get("/api/v1/architecture/study/study1/visible")
        assert vis.json()["id"] == arch_id


# =============================================================================
# DELETE /{id}
# =============================================================================

class TestDeleteRoute:
    async def test_delete_removes(self, client):
        files, data = _upload_files()
        up = await client.post("/api/v1/architecture/upload", files=files, data=data)
        arch_id = up.json()["id"]

        r = await client.delete(f"/api/v1/architecture/{arch_id}")
        assert r.status_code == 200

        # gone -> get now 404s
        got = await client.get(f"/api/v1/architecture/{arch_id}")
        assert got.status_code == 404