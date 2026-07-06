# tests/integration/test_hazard_mapping_repo.py
"""
Integration tests for HazardMappingRepository against a REAL MongoDB
(testcontainer). A mock would pass all of these while missing the actual
bugs — bulk_upsert's $setOnInsert/$set split, metadata round-tripping
through Mongo, and the ID-rename cascade across array + dict keys + nested field.

Requires Docker running (mongo:7.0 testcontainer). Marked `integration`.
"""

import pytest
import pytest_asyncio
from datetime import datetime

from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.models.hazard_mapping import HazardMappingUpdate

pytestmark = pytest.mark.integration


STUDY = "study1"
PROJECT = "proj1"
USER = "user@example.com"


def _meta(hazard_id: str, override_type: str = "manual") -> dict:
    """A hazard_metadata value in the camelCase shape that the real
    _upsert_mapping_results writes (alias keys, so it validates as HazardMetadata
    on read-back)."""
    return {
        "hazardId": hazard_id,
        "overrideType": override_type,
        "addedAt": datetime.utcnow().isoformat(),
        "addedBy": USER,
    }


def _mapping_doc(function_id: str, guideword_id: str, hazard_ids: list[str]) -> dict:
    return {
        "function_id": function_id,
        "guideword_id": guideword_id,
        "hazard_ids": hazard_ids,
        "hazard_metadata": {hid: _meta(hid) for hid in hazard_ids},
        "override_type": "manual",
        "notes": None,
    }


@pytest_asyncio.fixture
def repo(test_db):
    return HazardMappingRepository(test_db)


# =============================================================================
# bulk_upsert — idempotency and the $setOnInsert / $set split
# =============================================================================

class TestBulkUpsert:
    async def test_insert_then_read_back(self, repo):
        count = await repo.bulk_upsert(
            STUDY, PROJECT, USER, [_mapping_doc("F001", "GW001", ["H001", "H002"])]
        )
        assert count == 1
        mappings = await repo.get_by_study_id(STUDY)
        assert len(mappings) == 1
        m = mappings[0]
        assert m.hazard_ids == ["H001", "H002"]
        assert m.status == "in_progress"          # set on insert
        assert "H001" in m.hazard_metadata
        assert m.hazard_metadata["H001"].override_type == "manual"

    async def test_second_upsert_updates_without_clobbering_insert_fields(self, repo):
        # First insert
        await repo.bulk_upsert(STUDY, PROJECT, USER, [_mapping_doc("F001", "GW001", ["H001"])])
        first = (await repo.get_by_study_id(STUDY))[0]
        created_at_before = first.created_at

        # Mutate status so we can prove the re-upsert does NOT reset it
        await repo.update(str(first.id), HazardMappingUpdate(status="completed"))

        # Second upsert on the SAME (study, function, guideword) — new hazard set
        count = await repo.bulk_upsert(STUDY, PROJECT, USER, [_mapping_doc("F001", "GW001", ["H002", "H003"])])
        assert count == 1  # modified, not inserted

        after = (await repo.get_by_study_id(STUDY))[0]
        assert after.hazard_ids == ["H002", "H003"]        # $set overwrote
        assert after.created_at == created_at_before        # $setOnInsert preserved
        assert after.status == "completed"                  # NOT reset by upsert

    async def test_upsert_is_keyed_per_function_guideword(self, repo):
        await repo.bulk_upsert(STUDY, PROJECT, USER, [
            _mapping_doc("F001", "GW001", ["H001"]),
            _mapping_doc("F001", "GW002", ["H002"]),
            _mapping_doc("F002", "GW001", ["H003"]),
        ])
        mappings = await repo.get_by_study_id(STUDY)
        assert len(mappings) == 3  # distinct combos, not collapsed

    async def test_empty_docs_returns_zero(self, repo):
        assert await repo.bulk_upsert(STUDY, PROJECT, USER, []) == 0


# =============================================================================
# Delete-cascade mechanics the route relies on (prune a hazard from a mapping)
# =============================================================================

class TestHazardPruneMechanics:
    async def test_prune_hazard_from_mapping(self, repo):
        await repo.bulk_upsert(STUDY, PROJECT, USER, [_mapping_doc("F001", "GW001", ["H001", "H002"])])
        m = (await repo.get_by_study_id(STUDY))[0]

        # Simulate what the delete route does: drop H001 from ids + metadata
        remaining_ids = [h for h in m.hazard_ids if h != "H001"]
        remaining_meta = {k: v for k, v in m.hazard_metadata.items() if k != "H001"}
        await repo.update(str(m.id), HazardMappingUpdate(
            hazard_ids=remaining_ids, hazard_metadata=remaining_meta,
        ))

        updated = (await repo.get_by_study_id(STUDY))[0]
        assert updated.hazard_ids == ["H002"]
        assert "H001" not in updated.hazard_metadata
        assert "H002" in updated.hazard_metadata

    async def test_prune_last_hazard_leaves_empty_mapping(self, repo):
        await repo.bulk_upsert(STUDY, PROJECT, USER, [_mapping_doc("F001", "GW001", ["H001"])])
        m = (await repo.get_by_study_id(STUDY))[0]

        await repo.update(str(m.id), HazardMappingUpdate(hazard_ids=[], hazard_metadata={}))

        updated = (await repo.get_by_study_id(STUDY))[0]
        assert updated.hazard_ids == []          # this is what the route flags as an "empty mapping"
        assert updated.hazard_metadata == {}


# =============================================================================
# update_hazard_references — the ID-rename cascade (the fragile one)
# =============================================================================

class TestUpdateHazardReferences:
    @pytest.mark.xfail(
        reason="BUG: update_hazard_references checks value.get('hazard_id'), but "
               "metadata is stored under the camelCase alias 'hazardId' (per "
               "HazardMetadata serialize_by_alias). So the nested hazard_id field "
               "is never renamed — key and nested field disagree after a rename. "
               "Array rename and dict-key rename work; only the nested field is stale. "
               "Fix deferred to the hazard_id/hazardId convention pass. Remove this "
               "xfail when fixed — strict=True makes it fail as XPASS to flag itself.",
        strict=True,
    )
    async def test_rename_updates_ids_metadata_keys_and_nested_field(self, repo):
        await repo.bulk_upsert(STUDY, PROJECT, USER, [
            _mapping_doc("F001", "GW001", ["H001", "H002"]),
            _mapping_doc("F002", "GW001", ["H001"]),
            _mapping_doc("F003", "GW001", ["H099"]),   # untouched — no H001
        ])

        updated_count = await repo.update_hazard_references(STUDY, "H001", "H042")
        assert updated_count == 2  # only the two mappings referencing H001

        mappings = {(m.function_id, m.guideword_id): m for m in await repo.get_by_study_id(STUDY)}

        m1 = mappings[("F001", "GW001")]
        assert "H042" in m1.hazard_ids and "H001" not in m1.hazard_ids     # array renamed
        assert "H042" in m1.hazard_metadata and "H001" not in m1.hazard_metadata  # dict KEY renamed
        assert m1.hazard_metadata["H042"].hazard_id == "H042"              # nested field renamed
        assert "H002" in m1.hazard_ids                                     # sibling untouched

        m2 = mappings[("F002", "GW001")]
        assert m2.hazard_ids == ["H042"]

        m3 = mappings[("F003", "GW001")]
        assert m3.hazard_ids == ["H099"]                                   # untouched mapping intact

    async def test_rename_nonexistent_hazard_is_noop(self, repo):
        await repo.bulk_upsert(STUDY, PROJECT, USER, [_mapping_doc("F001", "GW001", ["H001"])])
        updated_count = await repo.update_hazard_references(STUDY, "H999", "H042")
        assert updated_count == 0
        m = (await repo.get_by_study_id(STUDY))[0]
        assert m.hazard_ids == ["H001"]