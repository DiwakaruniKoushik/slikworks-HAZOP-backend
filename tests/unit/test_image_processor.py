# tests/unit/test_image_processor.py
"""
Tests for ImageProcessor.process_image — the Claude Vision path.

The processor uses the Anthropic SDK (self._client.messages.create), NOT raw
httpx, so respx can't intercept it. Instead: build via object.__new__ (skips
__init__, so no anthropic.Anthropic client is constructed) and attach a fake
_client whose .messages.create() returns a fake response shaped like the SDK's
(.content[0].text). This lets us feed controlled "Claude output" and assert the
parse/validation branches.

No Mongo, no torch, no network.
"""

import pytest

from app.services.upload_processors import ImageProcessor


class _FakeContentBlock:
    def __init__(self, text):
        self.text = text


class _FakeResponse:
    def __init__(self, text):
        self.content = [_FakeContentBlock(text)]


class _FakeMessages:
    def __init__(self, text):
        self._text = text
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return _FakeResponse(self._text)


class _FakeClient:
    def __init__(self, text):
        self.messages = _FakeMessages(text)


def _processor(claude_returns: str) -> ImageProcessor:
    """ImageProcessor with __init__ bypassed and a fake Anthropic client that
    returns `claude_returns` as the response text."""
    p = object.__new__(ImageProcessor)
    p._client = _FakeClient(claude_returns)
    return p


# =============================================================================
# VALID PARSING
# =============================================================================

class TestValidParsing:
    async def test_valid_json_array_parsed(self):
        text = '[{"hazard_id": "H001", "name": "Fire", "description": null}]'
        p = _processor(text)
        items = await p.process_image("base64data", "image/png", "hazards", "study1")
        assert len(items) == 1
        assert items[0]["hazard_id"] == "H001"
        assert items[0]["name"] == "Fire"
        assert items[0]["hazop_study_id"] == "study1"
        assert items[0]["order"] == 1

    async def test_markdown_fenced_json_stripped(self):
        text = '```json\n[{"function_id": "F001", "name": "Braking", "description": null}]\n```'
        p = _processor(text)
        items = await p.process_image("b64", "image/png", "functions", "study1")
        assert len(items) == 1
        assert items[0]["function_id"] == "F001"

    async def test_description_carried_through(self):
        text = '[{"hazard_id": "H001", "name": "Fire", "description": "thermal event"}]'
        p = _processor(text)
        items = await p.process_image("b64", "image/png", "hazards", "study1")
        assert items[0]["description"] == "thermal event"

    async def test_null_description_omitted(self):
        text = '[{"hazard_id": "H001", "name": "Fire", "description": null}]'
        p = _processor(text)
        items = await p.process_image("b64", "image/png", "hazards", "study1")
        assert "description" not in items[0]

    async def test_non_dict_rows_skipped(self):
        # A stray non-dict element in the array is skipped, not fatal
        text = '[{"hazard_id": "H001", "name": "Fire"}, "garbage", 42]'
        p = _processor(text)
        items = await p.process_image("b64", "image/png", "hazards", "study1")
        assert len(items) == 1
        assert items[0]["hazard_id"] == "H001"


# =============================================================================
# MALFORMED OUTPUT
# =============================================================================

class TestMalformedOutput:
    async def test_invalid_json_raises_422(self):
        from fastapi import HTTPException
        p = _processor("this is not json at all")
        with pytest.raises(HTTPException) as exc:
            await p.process_image("b64", "image/png", "hazards", "study1")
        assert exc.value.status_code == 422
        assert "invalid json" in exc.value.detail.lower()

    async def test_json_object_not_array_raises_422(self):
        from fastapi import HTTPException
        p = _processor('{"hazard_id": "H001", "name": "Fire"}')  # object, not array
        with pytest.raises(HTTPException) as exc:
            await p.process_image("b64", "image/png", "hazards", "study1")
        assert exc.value.status_code == 422
        assert "array" in exc.value.detail.lower()


# =============================================================================
# ROW VALIDATION
# =============================================================================

class TestRowValidation:
    async def test_row_missing_id_raises_400(self):
        from fastapi import HTTPException
        p = _processor('[{"name": "Fire"}]')  # no hazard_id
        with pytest.raises(HTTPException) as exc:
            await p.process_image("b64", "image/png", "hazards", "study1")
        assert exc.value.status_code == 400

    async def test_row_missing_name_raises_400(self):
        from fastapi import HTTPException
        p = _processor('[{"hazard_id": "H001"}]')  # no name
        with pytest.raises(HTTPException) as exc:
            await p.process_image("b64", "image/png", "hazards", "study1")
        assert exc.value.status_code == 400

    async def test_empty_array_raises_400(self):
        from fastapi import HTTPException
        p = _processor("[]")  # Claude found nothing
        with pytest.raises(HTTPException) as exc:
            await p.process_image("b64", "image/png", "hazards", "study1")
        assert exc.value.status_code == 400
        assert "could not find" in exc.value.detail.lower()

    async def test_duplicate_ids_raise_400(self):
        from fastapi import HTTPException
        text = '[{"hazard_id": "H001", "name": "Fire"}, {"hazard_id": "H001", "name": "Smoke"}]'
        p = _processor(text)
        with pytest.raises(HTTPException) as exc:
            await p.process_image("b64", "image/png", "hazards", "study1")
        assert exc.value.status_code == 400
        assert "H001" in exc.value.detail


# =============================================================================
# ID FIELD PER DATA TYPE
# =============================================================================

class TestPerDataType:
    async def test_functions_use_function_id(self):
        text = '[{"function_id": "F001", "name": "Braking"}]'
        p = _processor(text)
        items = await p.process_image("b64", "image/png", "functions", "study1")
        assert items[0]["function_id"] == "F001"

    async def test_guidewords_use_guideword_id(self):
        text = '[{"guideword_id": "GW001", "name": "No"}]'
        p = _processor(text)
        items = await p.process_image("b64", "image/png", "guidewords", "study1")
        assert items[0]["guideword_id"] == "GW001"