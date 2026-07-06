# tests/security/test_inbuilt_hazards_admin.py
"""
SECURITY RED SPEC — inbuilt-hazards app-owner guard.

DISTINCT from project-role authorization. INBUILT_HAZARDS_ADMIN_EMAILS lists
the APP OWNERS who maintain the global inbuilt-hazard library in Mongo — a
different authorization axis from project members/roles.

The vulnerability: the guard identifies the caller via `requested_by`, an
UNAUTHENTICATED query parameter, instead of the verified token. So a non-owner
who knows a real owner's email can pass it as `requested_by` and mutate the
global library. Target behavior: gate on the verified token identity and ignore
the client-supplied param — a non-owner is rejected (403) even when they supply
a real owner's email.

xfail(strict=True): red until the guard is fixed to trust the token; flips to
XPASS the day it's fixed, forcing removal of the marker.

Route-level: uses the `client` fixture (Docker + torch on import).
"""

import pytest

from app.api.v1 import hazop_data  # module whose `settings` the guard reads

pytestmark = pytest.mark.security


KNOWN_OWNER = "owner@slikworks.app"       # a real app owner (on the allowlist)
NON_OWNER = "attacker@example.com"        # authenticated, but NOT an owner


@pytest.fixture
def configured_owner_allowlist(monkeypatch):
    """
    Make KNOWN_OWNER a configured app owner for the duration of one test.

    _get_admin_emails() re-reads settings.INBUILT_HAZARDS_ADMIN_EMAILS at call
    time, so patching the attribute on the live settings object is enough — no
    re-import of settings needed.
    """
    monkeypatch.setattr(
        hazop_data.settings, "INBUILT_HAZARDS_ADMIN_EMAILS", KNOWN_OWNER, raising=False
    )
    yield


class TestInbuiltHazardsAppOwnerGuard:
    @pytest.mark.xfail(
        strict=True,
        reason="Guard trusts the `requested_by` QUERY PARAM, not the verified token. "
               "A non-owner (authenticated as attacker@example.com) who supplies a REAL "
               "owner's email as requested_by currently succeeds (201) in mutating the "
               "global library. Target: gate on token identity, ignore the param -> 403. "
               "Distinct from project-role authz. Remove this xfail when the guard reads "
               "the token instead of the query param.",
    )
    async def test_nonowner_supplying_real_owner_email_is_rejected(
        self, client, make_identity, configured_owner_allowlist
    ):
        # Caller authenticates as a NON-owner...
        client.as_user(make_identity(email=NON_OWNER))
        # ...but spoofs a real owner's email via the trusted query param.
        r = await client.post(
            "/api/v1/hazop-data/inbuilt-hazards",
            params={"requested_by": KNOWN_OWNER},   # identity asserted by client, not token
            json={"hazard_id": "HZ-99", "name": "Test", "description": "Test hazard"},
        )
        # Target: rejected, because the guard should trust the token (attacker),
        # not the param (owner). Today it returns 201 -> this xfails.
        assert r.status_code == 403

    async def test_configured_owner_can_mutate_positive_control(
        self, client, make_identity, configured_owner_allowlist, test_db
    ):
        """
        Positive control (NOT xfail): a genuine owner mutating the library
        succeeds today AND must keep succeeding after the guard is fixed. This
        guards against a fix that over-restricts and locks owners out.

        NOTE: today the route only checks the `requested_by` param, so this
        passes trivially. After the fix (token-based), for this to still pass the
        authenticated identity must BE the owner — hence we authenticate as
        KNOWN_OWNER here, not just pass it as a param.
        """
        client.as_user(make_identity(email=KNOWN_OWNER))
        r = await client.post(
            "/api/v1/hazop-data/inbuilt-hazards",
            params={"requested_by": KNOWN_OWNER},
            json={"hazard_id": "HZ-OWNER-1", "name": "Owner Added", "description": "x"},
        )
        assert r.status_code == 201