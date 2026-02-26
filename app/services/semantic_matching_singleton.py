# app/services/semantic_matching_singleton.py

from motor.motor_asyncio import AsyncIOMotorDatabase
from app.services.semantic_matching_service import SemanticMatchingService

_semantic_service: SemanticMatchingService | None = None
_preloaded_model = None


def set_preloaded_model(model):
    """
    Called from main.py lifespan after the model is pre-loaded at startup.
    Stores the model so get_semantic_service can inject it instead of
    loading it again from disk/HuggingFace on the first API call.
    """
    global _preloaded_model
    _preloaded_model = model
    print(f"✅ Singleton: pre-loaded model registered ({type(model).__name__})")


async def get_semantic_service(db: AsyncIOMotorDatabase) -> SemanticMatchingService:
    global _semantic_service

    if _semantic_service is None:
        print("🚀 Initializing global SemanticMatchingService (one-time model loading)...")
        _semantic_service = SemanticMatchingService(db)

        # If the model was pre-loaded at startup, inject it directly so we
        # don't trigger another SentenceTransformer() constructor call
        # (which would try to hit HuggingFace again).
        if _preloaded_model is not None:
            _semantic_service.model = _preloaded_model
            print("✅ Singleton: injected pre-loaded model — skipped redundant download")
    else:
        # Service already exists — just update the db connection
        _semantic_service.set_db(db)

    return _semantic_service