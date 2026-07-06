# tests/unit/test_dedup.py
"""
Pure-logic test for the _dedup helper in hazard_mapping_service.

No Mongo, no app, no torch. _dedup is a module-level function
(list[str] -> list[str]) that removes duplicates while preserving
first-seen order. Tests pin that exact contract.
"""

from app.services.hazard_mapping_service import _dedup


class TestDedup:
    def test_empty_list(self):
        assert _dedup([]) == []

    def test_no_duplicates_unchanged(self):
        assert _dedup(["H001", "H002", "H003"]) == ["H001", "H002", "H003"]

    def test_removes_duplicates(self):
        assert _dedup(["H001", "H001", "H002"]) == ["H001", "H002"]

    def test_preserves_first_seen_order(self):
        # H003 appears before H001's repeat — order follows first occurrence,
        # not sorted order and not last-seen.
        assert _dedup(["H003", "H001", "H003", "H002", "H001"]) == ["H003", "H001", "H002"]

    def test_all_identical_collapses_to_one(self):
        assert _dedup(["H001", "H001", "H001"]) == ["H001"]

    def test_does_not_mutate_input(self):
        original = ["H001", "H001", "H002"]
        _dedup(original)
        assert original == ["H001", "H001", "H002"]