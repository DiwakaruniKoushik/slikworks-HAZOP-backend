# app/deps.py (HAZOP Backend)

"""
Dependency Injection for HAZOP Backend

Provides FastAPI dependencies for database and authentication.
Matches the pattern from FMEDA backend.
"""

from motor.motor_asyncio import AsyncIOMotorDatabase
from fastapi import Depends, Header, HTTPException
from datetime import datetime
import logging

from app.db import get_database
from app.config import settings

logger = logging.getLogger(__name__)

# ============================================================================
# DATABASE DEPENDENCY
# ============================================================================

async def get_db() -> AsyncIOMotorDatabase:
    """Get database connection."""
    return await get_database()


# ============================================================================
# SUPABASE AUTHENTICATION (SAME AS FMEDA BACKEND)
# ============================================================================

async def verify_supabase_token(
    authorization: str = Header(None),
) -> dict:
    """
    Verify Supabase JWT token using Supabase Python SDK.
    
    Production-ready with proper signature verification.
    
    Args:
        authorization: Bearer token from request header
    
    Returns:
        dict: {"id": "supabase_user_id", "email": "user@example.com"}
    
    Raises:
        HTTPException: 401 if token is invalid, expired, or missing
    """
    if not authorization:
        raise HTTPException(status_code=401, detail="Authorization header missing")
    
    try:
        scheme, token = authorization.split()
        if scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="Invalid auth scheme")
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid auth header")
    
    try:
        from supabase import create_client, Client
        
        supabase: Client = create_client(
            settings.SUPABASE_URL,
            settings.SUPABASE_ANON_KEY
        )
        
        response = supabase.auth.get_user(token)
        
        if not response or not response.user:
            raise HTTPException(status_code=401, detail="Invalid or expired token")
        
        return {
            "id": response.user.id,
            "email": response.user.email,
        }
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Token verification failed: {str(e)}")


async def get_mongo_user_id(
    user: dict = Depends(verify_supabase_token),
) -> str:
    """
    Get MongoDB ObjectId for Supabase user.
    
    Automatically creates MongoDB user if doesn't exist.
    Shares the same users collection with FMEA/FMEDA backends.
    
    Returns:
        str: MongoDB ObjectId as string
    """
    supabase_user_id = user["id"]
    email = user["email"]
    
    # Get database using the get_database function
    db = await get_database()
    
    # Check if user already exists with Supabase ID
    mongo_user = await db.users.find_one({"supabaseId": supabase_user_id})
    
    if mongo_user:
        return str(mongo_user["_id"])
    
    # Check for old user by email (migration)
    old_user = await db.users.find_one({
        "email": email,
        "supabaseId": {"$exists": False}
    })
    
    if old_user:
        # Link old user to Supabase
        await db.users.update_one(
            {"_id": old_user["_id"]},
            {"$set": {
                "supabaseId": supabase_user_id,
                "migratedAt": datetime.utcnow()
            }}
        )
        
        old_user_id = str(old_user["_id"])
        logger.info(f"✅ [HAZOP] Linked old user {old_user_id} to Supabase {supabase_user_id}")
        return old_user_id
    
    # Create new MongoDB user (usually created by FMEA backend first)
    new_user = {
        "supabaseId": supabase_user_id,
        "email": email,
        "name": email.split("@")[0],
        "createdAt": datetime.utcnow(),
        "lastLoginAt": datetime.utcnow(),
    }
    
    result = await db.users.insert_one(new_user)
    mongo_id = str(result.inserted_id)
    
    logger.info(f"✅ [HAZOP] Created MongoDB user {mongo_id} for Supabase {supabase_user_id}")
    
    return mongo_id