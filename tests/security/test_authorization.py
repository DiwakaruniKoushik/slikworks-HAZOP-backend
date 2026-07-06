# tests/security/test_authorization.py
"""
SECURITY RED SPECS — authorization behavior that does NOT exist yet.

HAZOP currently has NO backend authorization: authentication is absent on the
data/mapping/architecture routers, and no route checks project role or
membership. These specs encode the TARGET behavior (the three rules below) and
are expected to FAIL until a `require_role` dependency is added that reads the
caller's role from the shared `projects` collection.

Three rules being pinned:
  1. Authenticate everything (no token -> 401).
  2. Member-to-read (non-member -> 404/403 on another project's study).
  3. Editor-or-admin-to-write; reviewer is read-only (reviewer write -> 403).
     (Editor == admin for HAZOP; admin-only powers — invites, role assignment —
      live in the collaboration backend, not here.)

Every spec is xfail(strict=True): it stays `xfailed` while the gap exists, and
turns into a hard XPASS failure the moment authz is implemented — which is the
signal to delete the marker. Reason strings name the exact missing rule.

Route-level: uses the `client` fixture (needs Docker + loads torch on import).
"""

import pytest
import pytest_asyncio
from bson import ObjectId

pytestmark = pytest.mark.security


# =============================================================================
# HELPERS — seed a HAZOP study owned by a given project, in the DB the app reads
# =============================================================================

async def _seed_study(test_db, project_id: str) -> str:
    """Insert a minimal hazop_studies doc under a project. Returns hazop_id."""
    res = await test_db.hazop_studies.insert_one({
        "project_id": project_id,
        "name": "Study",
        "status": "draft",
        "version": 1,
        "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-01-01T00:00:00",
        "origin": "manual",
    })
    return str(res.inserted_id)


# =============================================================================
# RULE 1 — authentication required on the currently-open routers
# =============================================================================

class TestAuthenticationRequired:
    @pytest.mark.xfail(
        strict=True,
        reason="Rule 1: hazop-data routes depend only on get_db — no auth. "
               "A request with no Authorization header currently succeeds; target is 401.",
    )
    async def test_unauthenticated_function_create_is_rejected(self, client):
        # No auth header at all. Target: 401. Today: processed normally.
        r = await client.post("/api/v1/hazop-data/functions/manual", json={
            "projectId": "p1", "hazopStudyId": "s1", "uploadedBy": "x",
            "functions": [{"functionId": "F001", "name": "x"}],
        }, headers={})  # explicitly no bearer token
        assert r.status_code == 401

    @pytest.mark.xfail(
        strict=True,
        reason="Rule 1: hazard-mapping override create depends only on get_db — no auth. "
               "Target 401 for a tokenless request.",
    )
    async def test_unauthenticated_mapping_create_is_rejected(self, client):
        r = await client.post("/api/v1/hazard-mapping/override", json={
            "project_id": "p1", "hazop_study_id": "s1",
            "function_id": "F001", "guideword_id": "GW001",
            "hazard_ids": [], "created_by": "x",
        }, headers={})
        assert r.status_code == 401


# =============================================================================
# RULE 3 — reviewer is read-only (write attempts denied)
# =============================================================================

class TestReviewerIsReadOnly:
    @pytest.mark.xfail(
        strict=True,
        reason="Rule 3: no route checks role. A reviewer can currently create "
               "functions. Target 403 — reviewers are read-only.",
    )
    async def test_reviewer_cannot_create_function(self, client, test_db, seed_project, make_identity):
        owner = make_identity(email="owner@a.com")
        reviewer = make_identity(email="reviewer@a.com")
        project_id = await seed_project(owner, members=[(reviewer, "reviewer")])
        client.as_user(reviewer)

        r = await client.post("/api/v1/hazop-data/functions/manual", json={
            "projectId": project_id, "hazopStudyId": "s1", "uploadedBy": reviewer.email,
            "functions": [{"functionId": "F001", "name": "x"}],
        })
        assert r.status_code == 403

    @pytest.mark.xfail(
        strict=True,
        reason="Rule 3: reviewer can currently delete a study (hazop delete has no "
               "role check). Target 403.",
    )
    async def test_reviewer_cannot_delete_study(self, client, test_db, seed_project, make_identity):
        owner = make_identity(email="owner@a.com")
        reviewer = make_identity(email="reviewer@a.com")
        project_id = await seed_project(owner, members=[(reviewer, "reviewer")])
        hazop_id = await _seed_study(test_db, project_id)
        client.as_user(reviewer)

        r = await client.delete(f"/api/v1/hazop/{hazop_id}")
        assert r.status_code == 403


# =============================================================================
# RULE 3 (positive control) — editor CAN write
# =============================================================================

class TestEditorCanWrite:
    async def test_editor_can_create_function(self, client, test_db, seed_project, make_identity):
        # Positive spec (NOT xfail): target behavior is success. Today it also
        # succeeds — for the wrong reason (no check) — so it passes now and must
        # KEEP passing after require_role lands. Guards against over-restriction.
        owner = make_identity(email="owner@a.com")
        editor = make_identity(email="editor@a.com")
        project_id = await seed_project(owner, members=[(editor, "editor")])
        client.as_user(editor)

        r = await client.post("/api/v1/hazop-data/functions/manual", json={
            "projectId": project_id, "hazopStudyId": "s1", "uploadedBy": editor.email,
            "functions": [{"functionId": "F001", "name": "Control Speed"}],
        })
        assert r.status_code == 200


# =============================================================================
# RULE 2 — cross-tenant isolation (non-member cannot touch another project)
# =============================================================================

class TestCrossTenantIsolation:
    @pytest.mark.xfail(
        strict=True,
        reason="Rule 2: get_hazop_study fetches by _id with no membership check. "
               "A user on a different project can read project A's study. "
               "Target 404 or 403.",
    )
    async def test_nonmember_cannot_read_other_projects_study(self, client, test_db, seed_project, make_identity):
        owner_a = make_identity(email="owner-a@a.com")
        outsider = make_identity(email="outsider@b.com")  # NOT on project A
        project_a = await seed_project(owner_a)             # outsider is not a member
        await seed_project(outsider)                        # outsider has their own project
        hazop_id = await _seed_study(test_db, project_a)
        client.as_user(outsider)

        r = await client.get(f"/api/v1/hazop/{hazop_id}")
        assert r.status_code in (403, 404)

    @pytest.mark.xfail(
        strict=True,
        reason="Rule 2: delete_hazop_study has no membership check. An outsider "
               "can delete project A's study by id. Target 404 or 403.",
    )
    async def test_nonmember_cannot_delete_other_projects_study(self, client, test_db, seed_project, make_identity):
        owner_a = make_identity(email="owner-a@a.com")
        outsider = make_identity(email="outsider@b.com")
        project_a = await seed_project(owner_a)
        hazop_id = await _seed_study(test_db, project_a)
        client.as_user(outsider)

        r = await client.delete(f"/api/v1/hazop/{hazop_id}")
        assert r.status_code in (403, 404)


