# tests/unit/test_webhook_helper.py
"""
Unit tests for trigger_hazop_update_webhook.

respx-stubbed httpx (no real network), no Mongo, no torch.

The webhook is fire-and-forget: it notifies the collaboration backend after a
HAZOP mutation, but MUST NOT raise on failure — a down collaboration service
must never break the HAZOP request that triggered it. Every route relies on
this swallow-on-failure contract.
"""

import httpx
import pytest
import respx

from app.utils import webhook_helper as wh


def _collab_url_pattern():
    """Match any POST to the configured collaboration backend."""
    base = getattr(wh.settings, "COLLABORATION_BACKEND_URL", None) \
        or getattr(wh.settings, "COLLABORATION_SERVICE_URL", "http://127.0.0.1:5002")
    return base


class TestWebhookPayload:
    @respx.mock
    async def test_posts_expected_payload(self):
        route = respx.post(url__regex=r".*").mock(return_value=httpx.Response(200))
        await wh.trigger_hazop_update_webhook(
            project_id="proj1", user_email="user@example.com",
            update_type="worksheet", hazop_id="study1",
        )
        assert route.called
        sent = route.calls.last.request
        import json
        body = json.loads(sent.content)
        # payload carries the identifying fields (exact keys per webhook_helper)
        assert body.get("project_id") == "proj1" or body.get("projectId") == "proj1"
        assert "worksheet" in sent.content.decode()
        assert "study1" in sent.content.decode()


class TestWebhookSwallowsFailures:
    @respx.mock
    async def test_connection_error_does_not_raise(self):
        respx.post(url__regex=r".*").mock(side_effect=httpx.ConnectError("no route"))
        # Must return quietly, NOT raise.
        result = await wh.trigger_hazop_update_webhook(
            project_id="proj1", user_email="u", update_type="worksheet", hazop_id="s1",
        )
        assert result is None

    @respx.mock
    async def test_timeout_does_not_raise(self):
        respx.post(url__regex=r".*").mock(side_effect=httpx.ReadTimeout("slow"))
        result = await wh.trigger_hazop_update_webhook(
            project_id="proj1", user_email="u", update_type="worksheet", hazop_id="s1",
        )
        assert result is None

    @respx.mock
    async def test_non_200_does_not_raise(self):
        respx.post(url__regex=r".*").mock(return_value=httpx.Response(503))
        result = await wh.trigger_hazop_update_webhook(
            project_id="proj1", user_email="u", update_type="worksheet", hazop_id="s1",
        )
        assert result is None