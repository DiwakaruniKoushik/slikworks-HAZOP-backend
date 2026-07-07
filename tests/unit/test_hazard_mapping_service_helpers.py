# tests/unit/test_hazard_mapping_service_helpers.py
"""
Pure-helper tests for HazardMappingService._build_hazard_metadata and
._merge_metadata.

No Mongo, no torch. Both helpers touch only their arguments (not self.*), so
the service is instantiated via object.__new__ to skip __init__ (which would
construct the repos and require a db).

_merge_metadata has three branches that are easy to break:
  • existing hazard  -> PRESERVE its metadata (keep override_type/confidence/
                        added_by), only overriding `reason` if explicitly given
  • new hazard       -> CREATE fresh metadata from the update payload
  • removed hazard    -> PRUNE (absent from result)
A refactor that rebuilds all metadata fresh would wipe the original
override_type on existing hazards — these tests catch exactly that.
"""

import pytest

from app.services.hazard_mapping_service import HazardMappingService
from app.models.hazard_mapping import HazardMappingUpdate, HazardMetadata


def _service() -> HazardMappingService:
    """Repo-free instance (bypasses __init__); helpers use only their args."""
    return object.__new__(HazardMappingService)


class _Existing:
    """Minimal stand-in for the 'existing mapping' arg — only .hazard_metadata
    is read by _merge_metadata."""
    def __init__(self, hazard_metadata: dict):
        self.hazard_metadata = hazard_metadata


# =============================================================================
# _build_hazard_metadata
# =============================================================================

class TestBuildHazardMetadata:
    def test_builds_entry_per_id(self):
        svc = _service()
        out = svc._build_hazard_metadata(
            hazard_ids=["H001", "H002"],
            override_type="manual",
            created_by="user@example.com",
        )
        assert set(out.keys()) == {"H001", "H002"}
        assert isinstance(out["H001"], HazardMetadata)
        assert out["H001"].override_type == "manual"
        assert out["H001"].added_by == "user@example.com"

    def test_applies_per_hazard_confidence(self):
        svc = _service()
        out = svc._build_hazard_metadata(
            hazard_ids=["H001", "H002"],
            override_type="semantic",
            hazard_confidences={"H001": 0.9},   # H002 absent -> None
            created_by="u",
        )
        assert out["H001"].confidence == 0.9
        assert out["H002"].confidence is None

    def test_empty_ids_yields_empty_dict(self):
        assert _service()._build_hazard_metadata([], "manual") == {}


# =============================================================================
# _merge_metadata — preserve / create / prune
# =============================================================================

class TestMergeMetadata:
    def test_preserves_existing_entry(self):
        # Existing H001 is a semantic match with confidence — a merge that keeps
        # it in hazard_ids must NOT downgrade it to manual or lose confidence.
        svc = _service()
        existing = _Existing({
            "H001": HazardMetadata(
                hazard_id="H001", override_type="semantic",
                confidence=0.88, added_by="orig@x.com",
            ),
        })
        update = HazardMappingUpdate(hazard_ids=["H001"])  # still present

        merged = svc._merge_metadata(existing, update)

        assert merged["H001"].override_type == "semantic"   # preserved, not "manual"
        assert merged["H001"].confidence == 0.88            # preserved
        assert merged["H001"].added_by == "orig@x.com"      # preserved

    def test_creates_new_entry_for_added_hazard(self):
        svc = _service()
        existing = _Existing({
            "H001": HazardMetadata(hazard_id="H001", override_type="semantic"),
        })
        # H002 is new; override_type on the update applies to new entries
        update = HazardMappingUpdate(
            hazard_ids=["H001", "H002"],
            override_type="manual",
            hazard_confidences={"H002": 0.7},
        )

        merged = svc._merge_metadata(existing, update)

        assert set(merged.keys()) == {"H001", "H002"}
        assert merged["H002"].override_type == "manual"     # from update payload
        assert merged["H002"].confidence == 0.7
        assert merged["H001"].override_type == "semantic"   # existing preserved

    def test_prunes_removed_hazard(self):
        svc = _service()
        existing = _Existing({
            "H001": HazardMetadata(hazard_id="H001", override_type="manual"),
            "H002": HazardMetadata(hazard_id="H002", override_type="manual"),
        })
        # H002 dropped from the id list -> must be pruned from metadata
        update = HazardMappingUpdate(hazard_ids=["H001"])

        merged = svc._merge_metadata(existing, update)

        assert set(merged.keys()) == {"H001"}
        assert "H002" not in merged

    def test_reason_overridden_only_when_provided(self):
        svc = _service()
        existing = _Existing({
            "H001": HazardMetadata(
                hazard_id="H001", override_type="semantic", reason="original reason",
            ),
        })
        # Incoming metadata provides a new reason for H001
        update = HazardMappingUpdate(
            hazard_ids=["H001"],
            hazard_metadata={
                "H001": HazardMetadata(
                    hazard_id="H001", override_type="semantic", reason="new reason",
                ),
            },
        )

        merged = svc._merge_metadata(existing, update)
        assert merged["H001"].reason == "new reason"        # overridden
        assert merged["H001"].override_type == "semantic"   # still preserved

    def test_reason_preserved_when_update_has_no_metadata(self):
        svc = _service()
        existing = _Existing({
            "H001": HazardMetadata(
                hazard_id="H001", override_type="semantic", reason="keep me",
            ),
        })
        update = HazardMappingUpdate(hazard_ids=["H001"])  # no hazard_metadata

        merged = svc._merge_metadata(existing, update)
        assert merged["H001"].reason == "keep me"           # preserved