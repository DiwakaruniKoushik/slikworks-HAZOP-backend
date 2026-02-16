from app.services.semantic_matching_service import SemanticMatchingService
from app.db import get_database
from motor.motor_asyncio import AsyncIOMotorDatabase

# Global instance - loaded once at startup
_semantic_service: SemanticMatchingService | None = None

async def get_semantic_service(db: AsyncIOMotorDatabase) -> SemanticMatchingService:  # ✅ Add db parameter
    global _semantic_service
    
    if _semantic_service is None:
        print("🚀 Initializing global SemanticMatchingService (one-time model loading)...")
        _semantic_service = SemanticMatchingService(db)
        print("✅ Global SemanticMatchingService ready - model will be reused")
    else:
        # Update database connection (in case it changed)
        _semantic_service.set_db(db)
    
    return _semantic_service