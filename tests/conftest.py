# tests/conftest.py
"""
Shared fixtures for the HAZOP backend test suite.

Tiers:
  • unit         → no Mongo, no app, no torch  (fast; default loop)
  • integration  → real MongoDB via testcontainers  (marker: integration)
  • security     → red specs against auth behavior  (marker: security)

conftest imports NO app code at module level — heavy imports (app.main,
which transitively pulls sentence_transformers/torch) live inside the
fixtures that need them, so unit tests stay torch-free.
"""

from typing import AsyncIterator, Callable

import pytest
import pytest_asyncio
from bson import ObjectId
from httpx import ASGITransport, AsyncClient
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from testcontainers.mongodb import MongoDbContainer

TEST_DB_NAME = "hazop_test"


# =============================================================================
# MONGODB  (session-scoped container; per-test clean database)
# =============================================================================

@pytest.fixture(scope="session")
def mongo_url() -> str:
    """One throwaway MongoDB for the whole run. Real Mongo, not a mock."""
    with MongoDbContainer("mongo:7.0") as container:
        yield container.get_connection_url()


@pytest_asyncio.fixture
async def test_db(mongo_url: str) -> AsyncIterator[AsyncIOMotorDatabase]:
    """Clean database per test; dropped on teardown so no state leaks."""
    client = AsyncIOMotorClient(mongo_url)
    db = client[TEST_DB_NAME]
    try:
        yield db
    finally:
        await client.drop_database(TEST_DB_NAME)
        client.close()


# =============================================================================
# IDENTITY  (fake authenticated callers — Supabase is never hit)
# =============================================================================

class Identity:
    def __init__(self, mongo_id: str, email: str):
        self.mongo_id = mongo_id
        self.email = email


@pytest.fixture
def make_identity() -> Callable[..., Identity]:
    def _make(email: str = "user@example.com", mongo_id: str | None = None) -> Identity:
        return Identity(mongo_id or str(ObjectId()), email)
    return _make


# =============================================================================
# APP CLIENT  (in-process ASGI; lifespan NOT run, so the model never loads)
# =============================================================================

@pytest_asyncio.fixture
async def client(
    test_db: AsyncIOMotorDatabase,
    make_identity: Callable[..., Identity],
) -> AsyncIterator[AsyncClient]:
    """
    httpx client bound to the FastAPI app in-process. ASGITransport skips the
    lifespan, so the sentence-transformer model is never preloaded.

    Overrides (HAZOP-specific):
      get_db                → per-test testcontainer database
      get_mongo_user_id     → current identity's mongo id
      verify_supabase_token → current identity as {"id", "email"}

    Swap the caller mid-test with `client.as_user(identity)`.
    """
    from app.main import app  # lazy: pulls the app (and torch) only when used
    from app.deps import get_db, get_mongo_user_id, verify_supabase_token

    current = {"identity": make_identity()}

    async def _get_db() -> AsyncIOMotorDatabase:
        return test_db

    async def _get_mongo_user_id() -> str:
        return current["identity"].mongo_id

    async def _verify_token() -> dict:
        i = current["identity"]
        return {"id": i.mongo_id, "email": i.email}

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_mongo_user_id] = _get_mongo_user_id
    app.dependency_overrides[verify_supabase_token] = _verify_token

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        ac.as_user = lambda identity: current.update(identity=identity)  # type: ignore[attr-defined]
        yield ac

    app.dependency_overrides.clear()


# =============================================================================
# SEEDING  (build a project + membership the way collaboration does)
# =============================================================================

@pytest_asyncio.fixture
def seed_project(test_db: AsyncIOMotorDatabase):
    """
    Insert a project matching the collaboration backend's shape so the
    security specs can place a caller in a role. Owner userId is an ObjectId
    and auto-admin; members carry string userIds + role. Returns project_id.
    """
    async def _seed(owner: Identity, members: list[tuple[Identity, str]] | None = None) -> str:
        docs = [{"userId": owner.mongo_id, "email": owner.email, "role": "admin", "status": "accepted"}]
        for ident, role in (members or []):
            docs.append({"userId": ident.mongo_id, "email": ident.email, "role": role, "status": "accepted"})
        res = await test_db.projects.insert_one(
            {"name": "Test Project", "userId": ObjectId(owner.mongo_id), "members": docs}
        )
        return str(res.inserted_id)
    return _seed