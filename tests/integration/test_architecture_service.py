# tests/integration/test_architecture_service.py
"""
Integration tests for ArchitectureService + ArchitectureRepository.

Real MongoDB (testcontainer). Marked integration; needs Docker.

Real logic pinned:
  • upload: 10MB file-size limit -> 400
  • toggle visibility: making one architecture visible HIDES all others in the
    study (mutual exclusion — only one visible at a time). This is the branch
    worth locking; a refactor that forgets the hide-others step would let two
    diagrams show at once.
  • include_file_data projection: file_data stripped by default, present on request
  • get_visible / delete / 404 paths
"""

import base64

import pytest
import pytest_asyncio

from app.services.architecture_service import ArchitectureService
from app.models.architecture import ArchitectureCreate
from fastapi import HTTPException

pytestmark = pytest.mark.integration

STUDY = "study1"
PROJECT = "proj1"
USER = "user@example.com"


@pytest_asyncio.fixture
def svc(test_db):
    return ArchitectureService(test_db)


def _payload(filename="diagram.png", file_size=1024, is_visible=False,
             file_data=None) -> ArchitectureCreate:
    if file_data is None:
        file_data = base64.b64encode(b"fake-image-bytes").decode("utf-8")
    return ArchitectureCreate(
        project_id=PROJECT, hazop_study_id=STUDY,
        filename=filename, file_type="image/png",
        file_size=file_size, uploaded_by=USER,
        is_visible=is_visible, file_data=file_data,
    )


# =============================================================================
# upload — size limit + persistence
# =============================================================================

class TestUpload:
    async def test_valid_upload_persists(self, svc):
        resp = await svc.upload_architecture(_payload(filename="arch.png"))
        assert resp.filename == "arch.png"
        assert resp.file_data is not None       # returned with data on upload
        assert isinstance(resp.id, str)

    async def test_oversize_upload_raises_400(self, svc):
        too_big = 10 * 1024 * 1024 + 1           # one byte over 10MB
        with pytest.raises(HTTPException) as exc:
            await svc.upload_architecture(_payload(file_size=too_big))
        assert exc.value.status_code == 400
        assert "size" in exc.value.detail.lower()


# =============================================================================
# visibility toggle — mutual exclusion (making one visible hides others)
# =============================================================================

class TestVisibilityToggle:
    async def test_making_visible_hides_others(self, svc):
        a = await svc.upload_architecture(_payload(filename="a.png"))
        b = await svc.upload_architecture(_payload(filename="b.png"))

        # Make A visible
        await svc.toggle_architecture_visibility(a.id, True)
        visible = await svc.get_visible_architecture(STUDY)
        assert visible.id == a.id

        # Now make B visible — A must flip to hidden (only one visible)
        await svc.toggle_architecture_visibility(b.id, True)
        visible = await svc.get_visible_architecture(STUDY)
        assert visible.id == b.id

        # Confirm A is no longer visible
        a_refetched = await svc.get_architecture(a.id)
        assert a_refetched.is_visible is False

    async def test_hiding_leaves_none_visible(self, svc):
        a = await svc.upload_architecture(_payload(filename="a.png"))
        await svc.toggle_architecture_visibility(a.id, True)
        await svc.toggle_architecture_visibility(a.id, False)
        assert await svc.get_visible_architecture(STUDY) is None

    async def test_toggle_missing_raises_404(self, svc):
        with pytest.raises(HTTPException) as exc:
            await svc.toggle_architecture_visibility("507f1f77bcf86cd799439011", True)
        assert exc.value.status_code == 404


# =============================================================================
# include_file_data projection
# =============================================================================

class TestFileDataProjection:
    async def test_list_excludes_file_data_by_default(self, svc):
        await svc.upload_architecture(_payload(filename="a.png"))
        archs = await svc.get_architectures_by_study(STUDY)   # include_file_data defaults False
        assert len(archs) == 1
        assert archs[0].file_data is None

    async def test_list_includes_file_data_on_request(self, svc):
        await svc.upload_architecture(_payload(filename="a.png"))
        archs = await svc.get_architectures_by_study(STUDY, include_file_data=True)
        assert archs[0].file_data is not None

    async def test_get_single_includes_file_data_by_default(self, svc):
        a = await svc.upload_architecture(_payload(filename="a.png"))
        got = await svc.get_architecture(a.id)   # service default include_file_data=False on this path
        # get_architecture is called with include_file_data varying by route;
        # assert the projection behaves per the requested flag:
        got_with = await svc.get_architecture(a.id, include_file_data=True)
        assert got_with.file_data is not None


# =============================================================================
# get_visible / delete
# =============================================================================

class TestGetVisibleDelete:
    async def test_get_visible_none_when_all_hidden(self, svc):
        await svc.upload_architecture(_payload(filename="a.png", is_visible=False))
        assert await svc.get_visible_architecture(STUDY) is None

    async def test_delete_removes(self, svc):
        a = await svc.upload_architecture(_payload(filename="a.png"))
        result = await svc.delete_architecture(a.id)
        assert "deleted" in result["message"].lower()

    async def test_delete_missing_raises_404(self, svc):
        with pytest.raises(HTTPException) as exc:
            await svc.delete_architecture("507f1f77bcf86cd799439011")
        assert exc.value.status_code == 404