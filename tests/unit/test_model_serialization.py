# tests/unit/test_model_serialization.py
"""
Model round-trip / serialization tests.

Pins the snake_case <-> camelCase wire contract that the frontend depends on.
No Mongo, no app, no torch — pure Pydantic construction + model_dump.

Three distinct camelCase mechanisms are exercised, because each emits by a
different rule and a regression in any one silently breaks the wire format:
  • HazardMetadata      : alias= + serialize_by_alias  (bidirectional)
  • HazardMappingResponse: serialization_alias= (output-only)
  • *Response (hazop_data): to_camel alias_generator
"""

from datetime import datetime

from app.models.hazard_mapping import (
    HazardMetadata,
    HazardMappingResponse,
)
from app.models.hazop_data import (
    FunctionResponse,
    GuidewordResponse,
    HazardResponse,
)


# =============================================================================
# HazardMetadata — bidirectional (accepts snake OR camel; emits camel)
# =============================================================================

class TestHazardMetadata:
    def test_accepts_snake_case_input(self):
        m = HazardMetadata(hazard_id="H001", override_type="manual")
        assert m.hazard_id == "H001"
        assert m.override_type == "manual"

    def test_accepts_camel_case_input(self):
        # populate_by_name=True means the camelCase alias also works on input.
        m = HazardMetadata(hazardId="H001", overrideType="semantic")
        assert m.hazard_id == "H001"
        assert m.override_type == "semantic"

    def test_dumps_camel_case(self):
        # serialize_by_alias=True -> model_dump() emits camelCase keys.
        m = HazardMetadata(hazard_id="H001", override_type="manual", confidence=0.9)
        dumped = m.model_dump()
        assert "hazardId" in dumped
        assert "overrideType" in dumped
        assert "addedAt" in dumped
        assert dumped["hazardId"] == "H001"
        assert dumped["overrideType"] == "manual"
        # snake_case keys must NOT leak into the wire payload
        assert "hazard_id" not in dumped
        assert "override_type" not in dumped

    def test_round_trip_snake_to_camel_to_snake(self):
        original = HazardMetadata(hazard_id="H001", override_type="llm_matching", confidence=0.75)
        dumped = original.model_dump()             # camelCase
        rebuilt = HazardMetadata(**dumped)         # camelCase back in (populate_by_name)
        assert rebuilt.hazard_id == original.hazard_id
        assert rebuilt.override_type == original.override_type
        assert rebuilt.confidence == original.confidence


# =============================================================================
# HazardMappingResponse — serialization_alias (output-only camelCase)
# =============================================================================

class TestHazardMappingResponse:
    def _make(self) -> HazardMappingResponse:
        return HazardMappingResponse(
            id="507f1f77bcf86cd799439011",
            project_id="proj1",
            hazop_study_id="study1",
            function_id="F001",
            guideword_id="GW001",
            hazard_ids=["H001", "H002"],
            hazard_details=[{"hazardId": "H001", "hazardName": "Fire"}],
            hazard_metadata={
                "H001": HazardMetadata(hazard_id="H001", override_type="manual"),
            },
            status="in_progress",
            created_by="user@example.com",
            created_at=datetime(2026, 1, 1),
            updated_at=datetime(2026, 1, 1),
        )

    def test_dump_by_alias_emits_camel_case(self):
        dumped = self._make().model_dump(by_alias=True)
        for key in ("projectId", "hazopStudyId", "functionId", "guidewordId",
                    "hazardIds", "hazardDetails", "createdBy", "createdAt", "updatedAt"):
            assert key in dumped, f"missing wire key: {key}"

    def test_snake_case_not_leaked(self):
        dumped = self._make().model_dump(by_alias=True)
        for key in ("project_id", "hazop_study_id", "function_id", "guideword_id"):
            assert key not in dumped

    def test_nested_hazard_metadata_serializes_to_camel(self):
        # The nested HazardMetadata values must themselves emit camelCase —
        # nested serialization is the classic place this silently breaks.
        dumped = self._make().model_dump(by_alias=True)
        meta = dumped["hazardMetadata"]["H001"]
        assert meta["hazardId"] == "H001"
        assert meta["overrideType"] == "manual"
        assert "hazard_id" not in meta


# =============================================================================
# hazop_data responses — to_camel alias_generator
# =============================================================================

class TestHazopDataResponses:
    def test_function_response_camel_keys(self):
        r = FunctionResponse(
            id="1", project_id="p1", hazop_study_id="s1",
            name="Control Speed", function_id="F001",
            created_at=datetime(2026, 1, 1), updated_at=datetime(2026, 1, 1),
            upload_method="manual",
        )
        dumped = r.model_dump(by_alias=True)
        assert dumped["functionId"] == "F001"
        assert dumped["hazopStudyId"] == "s1"
        assert dumped["projectId"] == "p1"
        assert dumped["uploadMethod"] == "manual"
        assert "hazop_study_id" not in dumped

    def test_guideword_response_camel_keys(self):
        r = GuidewordResponse(
            id="1", project_id="p1", hazop_study_id="s1",
            name="No/None", guideword_id="GW001",
            created_at=datetime(2026, 1, 1), updated_at=datetime(2026, 1, 1),
            upload_method="manual",
        )
        dumped = r.model_dump(by_alias=True)
        assert dumped["guidewordId"] == "GW001"
        assert dumped["hazopStudyId"] == "s1"

    def test_hazard_response_camel_keys_and_severity(self):
        r = HazardResponse(
            id="1", project_id="p1", hazop_study_id="s1",
            name="Fire", hazard_id="H001", severity="High",
            created_at=datetime(2026, 1, 1), updated_at=datetime(2026, 1, 1),
            upload_method="manual",
        )
        dumped = r.model_dump(by_alias=True)
        assert dumped["hazardId"] == "H001"
        assert dumped["severity"] == "High"
        assert dumped["hazopStudyId"] == "s1"