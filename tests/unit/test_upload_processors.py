# tests/unit/test_upload_processors.py
"""
Pure-logic tests for the HAZOP upload processors.

No Mongo, no app, no network, no torch. Targets:
  • ExcelProcessor._check_duplicate_ids   (shared duplicate guard)
  • ExcelProcessor.validate_excel_data     (dict -> Pydantic)
  • ExcelProcessor.process_excel           (async; full parse path)
  • ManualProcessor.process_manual_data    (manual entry path)

Every failing-case assertion checks BOTH the 400 status and a substring of
the detail message, so a future refactor that changes the error text fails
here on purpose rather than silently drifting.
"""

import io

import pandas as pd
import pytest
from fastapi import HTTPException

from app.models.hazop_data import FunctionCreate, GuidewordCreate, HazardCreate
from app.services.upload_processors import ExcelProcessor, ManualProcessor


# =============================================================================
# HELPERS
# =============================================================================

def _excel_bytes(rows: list[list], columns: list[str]) -> bytes:
    """Build an in-memory .xlsx from rows/columns. None cell -> blank -> NaN
    on read, which is how we simulate an empty ID/name cell."""
    buf = io.BytesIO()
    pd.DataFrame(rows, columns=columns).to_excel(buf, index=False, engine="openpyxl")
    return buf.getvalue()


# =============================================================================
# _check_duplicate_ids  (shared guard)
# =============================================================================

class TestCheckDuplicateIds:
    def test_no_duplicates_passes(self):
        items = [{"function_id": "F001"}, {"function_id": "F002"}]
        # Should not raise.
        ExcelProcessor._check_duplicate_ids(items, "function_id")

    def test_duplicate_raises_400_naming_the_id(self):
        items = [{"function_id": "F001"}, {"function_id": "F001"}]
        with pytest.raises(HTTPException) as exc:
            ExcelProcessor._check_duplicate_ids(items, "function_id")
        assert exc.value.status_code == 400
        assert "F001" in exc.value.detail


# =============================================================================
# validate_excel_data  (dict -> Pydantic model)
# =============================================================================

class TestValidateExcelData:
    def test_valid_functions_return_models(self):
        items = [{"function_id": "F001", "name": "Control Speed"}]
        out = ExcelProcessor.validate_excel_data(items, "functions")
        assert len(out) == 1
        assert isinstance(out[0], FunctionCreate)
        assert out[0].function_id == "F001"
        assert out[0].name == "Control Speed"

    def test_missing_required_field_raises_400(self):
        # No function_id -> model validation fails -> 400
        items = [{"name": "Control Speed"}]
        with pytest.raises(HTTPException) as exc:
            ExcelProcessor.validate_excel_data(items, "functions")
        assert exc.value.status_code == 400
        assert "Invalid data format" in exc.value.detail


# =============================================================================
# process_excel  (async; full parse path)
# =============================================================================

class TestProcessExcel:
    async def test_valid_sheet_parses(self):
        data = _excel_bytes(
            [["F001", "Control Speed"], ["F002", "Monitor Pressure"]],
            ["Function ID", "Function Name"],
        )
        items = await ExcelProcessor.process_excel(data, "functions", "study1")
        assert len(items) == 2
        assert items[0]["function_id"] == "F001"
        assert items[0]["name"] == "Control Speed"
        assert items[0]["hazop_study_id"] == "study1"

    async def test_description_column_flows_through(self):
        data = _excel_bytes(
            [["F001", "Control Speed", "keeps set speed"]],
            ["Function ID", "Function Name", "Description"],
        )
        items = await ExcelProcessor.process_excel(data, "functions", "study1")
        assert items[0]["description"] == "keeps set speed"

    async def test_missing_required_column_raises_400(self):
        data = _excel_bytes([["F001"]], ["Function ID"])  # no "Function Name"
        with pytest.raises(HTTPException) as exc:
            await ExcelProcessor.process_excel(data, "functions", "study1")
        assert exc.value.status_code == 400
        assert "Function Name" in exc.value.detail

    async def test_empty_id_cell_raises_400(self):
        data = _excel_bytes([[None, "Control Speed"]], ["Function ID", "Function Name"])
        with pytest.raises(HTTPException) as exc:
            await ExcelProcessor.process_excel(data, "functions", "study1")
        assert exc.value.status_code == 400
        assert "Function ID" in exc.value.detail

    async def test_empty_name_cell_raises_400(self):
        data = _excel_bytes([["F001", None]], ["Function ID", "Function Name"])
        with pytest.raises(HTTPException) as exc:
            await ExcelProcessor.process_excel(data, "functions", "study1")
        assert exc.value.status_code == 400
        assert "Function Name" in exc.value.detail

    async def test_duplicate_ids_raise_400(self):
        data = _excel_bytes(
            [["F001", "A"], ["F001", "B"]], ["Function ID", "Function Name"]
        )
        with pytest.raises(HTTPException) as exc:
            await ExcelProcessor.process_excel(data, "functions", "study1")
        assert exc.value.status_code == 400
        assert "F001" in exc.value.detail

    async def test_empty_sheet_raises_400(self):
        data = _excel_bytes([], ["Function ID", "Function Name"])
        with pytest.raises(HTTPException) as exc:
            await ExcelProcessor.process_excel(data, "functions", "study1")
        assert exc.value.status_code == 400
        assert "No valid data" in exc.value.detail

    async def test_garbage_bytes_raise_500(self):
        with pytest.raises(HTTPException) as exc:
            await ExcelProcessor.process_excel(b"not an excel file", "functions", "study1")
        assert exc.value.status_code == 500


# =============================================================================
# ManualProcessor.process_manual_data
# =============================================================================

class TestManualProcessor:
    @pytest.mark.parametrize(
        "data_type, id_field, model_cls",
        [
            ("functions", "function_id", FunctionCreate),
            ("guidewords", "guideword_id", GuidewordCreate),
            ("hazards", "hazard_id", HazardCreate),
        ],
    )
    def test_valid_returns_models_with_defaults(self, data_type, id_field, model_cls):
        items = [{id_field: "X001", "name": "Something"}]
        out = ManualProcessor.process_manual_data(items, data_type, "study1")
        assert len(out) == 1
        assert isinstance(out[0], model_cls)
        assert getattr(out[0], id_field) == "X001"
        # Defaults injected in place on the source dicts:
        assert items[0]["hazop_study_id"] == "study1"
        assert items[0]["order"] == 1

    def test_description_flows_through(self):
        items = [{"function_id": "F001", "name": "x", "description": "desc"}]
        out = ManualProcessor.process_manual_data(items, "functions", "study1")
        assert out[0].description == "desc"

    def test_missing_id_field_raises_400(self):
        items = [{"name": "Control Speed"}]  # no function_id
        with pytest.raises(HTTPException) as exc:
            ManualProcessor.process_manual_data(items, "functions", "study1")
        assert exc.value.status_code == 400
        assert "function_id is required" in exc.value.detail

    def test_missing_name_raises_400(self):
        items = [{"function_id": "F001"}]  # no name
        with pytest.raises(HTTPException) as exc:
            ManualProcessor.process_manual_data(items, "functions", "study1")
        assert exc.value.status_code == 400
        assert "name is required" in exc.value.detail

    def test_duplicate_ids_raise_400(self):
        items = [{"function_id": "F001", "name": "A"}, {"function_id": "F001", "name": "B"}]
        with pytest.raises(HTTPException) as exc:
            ManualProcessor.process_manual_data(items, "functions", "study1")
        assert exc.value.status_code == 400
        assert "F001" in exc.value.detail