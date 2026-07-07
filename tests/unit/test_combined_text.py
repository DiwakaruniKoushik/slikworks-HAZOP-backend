# tests/unit/test_combined_text.py
"""
Unit tests for SemanticMatchingService._create_combined_text.

Pure function — no model, no Mongo, no async. Maps a guideword to a
natural-language deviation phrase (14 keyed interpretations + fallback) and
wraps it in the retrieval prefix. object.__new__ bypasses __init__ so no model
loads.

Behavior pinned:
  • known guideword -> its interpretation, with the function name interpolated
  • case-insensitive match (gw_lower)
  • SUBSTRING match, first-match-wins over dict insertion order
  • unknown guideword -> generic fallback phrase
  • output always wrapped in the "Represent this safety hazard scenario..." prefix
"""

import pytest

from app.services.semantic_matching_service import SemanticMatchingService

PREFIX = "Represent this safety hazard scenario for retrieval: "


def _svc() -> SemanticMatchingService:
    return object.__new__(SemanticMatchingService)


class TestCreateCombinedText:
    def test_no_maps_to_absence(self):
        out = _svc()._create_combined_text("Braking", "No")
        assert out == PREFIX + "complete absence or failure of: Braking"

    def test_more_maps_to_excessive(self):
        out = _svc()._create_combined_text("Pressure", "More")
        assert out == PREFIX + "excessive or too high level of: Pressure"

    def test_reverse_maps_to_opposite(self):
        out = _svc()._create_combined_text("Flow", "Reverse")
        assert out == PREFIX + "reverse or opposite direction of: Flow"

    def test_as_well_as_multiword_key(self):
        # "as well as" is a multi-word key — confirm it matches
        out = _svc()._create_combined_text("Heating", "As Well As")
        assert out == PREFIX + "additional unintended occurrence alongside: Heating"

    def test_case_insensitive_and_no_intercepts_none(self):
        # Uppercase matches via gw_lower. NOTE: "NONE" -> "none", and "no" is a
        # substring of "none" AND comes first in dict order, so "no" wins —
        # the "none" interpretation is unreachable for the literal guideword
        # "None". This pins that real (subtle) substring-first-match behavior.
        out = _svc()._create_combined_text("Braking", "NONE")
        assert out == PREFIX + "complete absence or failure of: Braking"

    def test_unknown_guideword_falls_back(self):
        out = _svc()._create_combined_text("Cooling", "Sideways")
        assert out == PREFIX + "Sideways deviation in: Cooling"

    def test_function_name_interpolated(self):
        out = _svc()._create_combined_text("Temperature Control", "Less")
        assert "Temperature Control" in out
        assert "insufficient or too low level of" in out

    def test_substring_match_within_longer_guideword(self):
        # "more" is a substring of "moreover" -> matches the "more" interpretation
        # (documents the substring-match behavior, first-match-wins over dict order)
        out = _svc()._create_combined_text("Flow", "Moreover")
        assert out == PREFIX + "excessive or too high level of: Flow"