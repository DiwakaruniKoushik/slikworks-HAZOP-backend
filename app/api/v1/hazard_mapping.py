# app/api/v1/hazard_mapping.py

from fastapi import APIRouter, Depends, HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List, Literal
from bson import ObjectId

from app.deps import get_db, verify_supabase_token
from app.services.hazard_mapping_service import HazardMappingService
from app.utils.webhook_helper import trigger_hazop_update_webhook
from app.models.hazard_mapping import (
    HazardMappingCreate,
    HazardMappingUpdate,
    HazardMappingResponse,
    AddCommentRequest,
    CommentResponse,
)

router = APIRouter()


# =============================================================================
# HELPERS
# =============================================================================

async def _get_user_email(user_id: str, db: AsyncIOMotorDatabase) -> str:
    """Resolve a MongoDB user ID to an email address, falling back to the ID itself."""
    try:
        user = await db.users.find_one({"_id": ObjectId(user_id)})
        if user and "email" in user:
            return user["email"]
    except Exception:
        pass
    return user_id


async def _webhook(mapping, current_user: dict, db: AsyncIOMotorDatabase):
    """Fire a worksheet webhook if the mapping has a resolvable project."""
    if mapping:
        await trigger_hazop_update_webhook(
            project_id=mapping.project_id,
            user_email=current_user.get("email", "unknown"),
            update_type="worksheet",
            hazop_id=mapping.hazop_study_id,
        )


# =============================================================================
# MAPPING CRUD
# =============================================================================

@router.post("/override", response_model=HazardMappingResponse, status_code=status.HTTP_201_CREATED)
async def create_hazard_override(
    mapping: HazardMappingCreate,
    db:      AsyncIOMotorDatabase = Depends(get_db),
):
    svc        = HazardMappingService(db)
    result     = await svc.create_override(mapping)
    user_email = await _get_user_email(mapping.created_by, db)
    await trigger_hazop_update_webhook(
        project_id=mapping.project_id,
        user_email=user_email,
        update_type="worksheet",
        hazop_id=mapping.hazop_study_id,
    )
    return result


@router.get("/override/{hazop_study_id}/{function_id}/{guideword_id}", response_model=HazardMappingResponse)
async def get_hazard_override(
    hazop_study_id: str,
    function_id:    str,
    guideword_id:   str,
    db:             AsyncIOMotorDatabase = Depends(get_db),
):
    return await HazardMappingService(db).get_override(hazop_study_id, function_id, guideword_id)


@router.get("/overrides/{hazop_study_id}", response_model=List[HazardMappingResponse])
async def get_all_overrides(
    hazop_study_id: str,
    db:             AsyncIOMotorDatabase = Depends(get_db),
):
    return await HazardMappingService(db).get_all_overrides(hazop_study_id)


@router.patch("/override/{mapping_id}", response_model=HazardMappingResponse)
async def update_hazard_override(
    mapping_id:   str,
    update_data:  HazardMappingUpdate,
    db:           AsyncIOMotorDatabase = Depends(get_db),
    current_user: dict                 = Depends(verify_supabase_token),
):
    svc     = HazardMappingService(db)
    mapping = await svc.mapping_repo.get_by_id(mapping_id)
    result  = await svc.update_override(mapping_id, update_data)
    await _webhook(mapping, current_user, db)
    return result


@router.delete("/override/{hazop_study_id}/{function_id}/{guideword_id}")
async def delete_hazard_override(
    hazop_study_id: str,
    function_id:    str,
    guideword_id:   str,
    db:             AsyncIOMotorDatabase = Depends(get_db),
    current_user:   dict                 = Depends(verify_supabase_token),
):
    svc     = HazardMappingService(db)
    mapping = await svc.mapping_repo.get_by_function_guideword(hazop_study_id, function_id, guideword_id)
    result  = await svc.delete_override(hazop_study_id, function_id, guideword_id)
    await _webhook(mapping, current_user, db)
    return result


# =============================================================================
# STATUS
# =============================================================================

@router.patch("/override/{mapping_id}/status", response_model=HazardMappingResponse)
async def update_mapping_status(
    mapping_id:   str,
    status_value: Literal["in_progress", "in_review", "completed"],
    db:           AsyncIOMotorDatabase = Depends(get_db),
    current_user: dict                 = Depends(verify_supabase_token),
):
    svc     = HazardMappingService(db)
    mapping = await svc.mapping_repo.get_by_id(mapping_id)
    if not mapping:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping not found")

    result = await svc.update_override(mapping_id, HazardMappingUpdate(status=status_value))
    await _webhook(mapping, current_user, db)
    return result


# =============================================================================
# COMMENTS
# =============================================================================

@router.post("/override/{mapping_id}/comments", response_model=HazardMappingResponse)
async def add_comment(
    mapping_id:   str,
    comment:      AddCommentRequest,
    db:           AsyncIOMotorDatabase = Depends(get_db),
    current_user: dict                 = Depends(verify_supabase_token),
):
    svc     = HazardMappingService(db)
    mapping = await svc.mapping_repo.get_by_id(mapping_id)
    if not mapping:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping not found")

    result = await svc.add_comment(mapping_id, comment)
    await _webhook(mapping, current_user, db)
    return result


@router.get("/override/{mapping_id}/comments", response_model=List[CommentResponse])
async def get_comments(
    mapping_id: str,
    db:         AsyncIOMotorDatabase = Depends(get_db),
):
    svc     = HazardMappingService(db)
    mapping = await svc.mapping_repo.get_by_id(mapping_id)
    if not mapping:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping not found")

    return [
        CommentResponse(
            id=c.id, user_id=c.user_id, user_name=c.user_name,
            text=c.text, timestamp=c.timestamp,
        )
        for c in mapping.comments
    ]