# app/api/v1/hazard_mapping.py

from fastapi import APIRouter, Depends, HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List, Literal
from app.deps import get_db, verify_supabase_token
from app.services.hazard_mapping_service import HazardMappingService
from app.utils.webhook_helper import trigger_hazop_update_webhook
from app.models.hazard_mapping import (
    HazardMappingCreate,
    HazardMappingUpdate,
    HazardMappingResponse,
    AddCommentRequest,
    CommentResponse
)

router = APIRouter()


@router.post("/override", response_model=HazardMappingResponse, status_code=status.HTTP_201_CREATED)
async def create_hazard_override(
    mapping: HazardMappingCreate,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Create a manual override for Function+Guideword → Hazards mapping"""
    service = HazardMappingService(db)
    result = await service.create_override(mapping)
    
    await trigger_hazop_update_webhook(
        project_id=mapping.project_id,
        user_email=mapping.created_by,
        update_type="worksheet",
        hazop_id=mapping.hazop_study_id
    )
    
    return result


@router.get("/override/{hazop_study_id}/{function_id}/{guideword_id}", response_model=HazardMappingResponse)
async def get_hazard_override(
    hazop_study_id: str,
    function_id: str,
    guideword_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Get manual override for specific Function+Guideword pair
    
    Returns 404 if no override exists for this pair
    """
    service = HazardMappingService(db)
    return await service.get_override(hazop_study_id, function_id, guideword_id)


@router.get("/overrides/{hazop_study_id}", response_model=List[HazardMappingResponse])
async def get_all_overrides(
    hazop_study_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Get all manual overrides for a HAZOP study
    """
    service = HazardMappingService(db)
    return await service.get_all_overrides(hazop_study_id)


@router.patch("/override/{mapping_id}", response_model=HazardMappingResponse)
async def update_hazard_override(
    mapping_id: str,
    update_data: HazardMappingUpdate,
    db: AsyncIOMotorDatabase = Depends(get_db),
    current_user: dict = Depends(verify_supabase_token)
):
    """Update an existing manual override"""
    service = HazardMappingService(db)
    
    mapping = await service.mapping_repo.get_by_id(mapping_id)
    project_id = mapping.project_id if mapping else None
    hazop_study_id = mapping.hazop_study_id if mapping else None
    
    result = await service.update_override(mapping_id, update_data)
    
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email=current_user.get("email", "unknown"),
            update_type="worksheet",
            hazop_id=hazop_study_id
        )
    
    return result


@router.delete("/override/{hazop_study_id}/{function_id}/{guideword_id}")
async def delete_hazard_override(
    hazop_study_id: str,
    function_id: str,
    guideword_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db),
    current_user: dict = Depends(verify_supabase_token)
):
    """Delete manual override for Function+Guideword pair"""
    service = HazardMappingService(db)
    
    mapping = await service.mapping_repo.get_by_function_guideword(
        hazop_study_id, function_id, guideword_id
    )
    project_id = mapping.project_id if mapping else None
    
    result = await service.delete_override(hazop_study_id, function_id, guideword_id)
    
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email=current_user.get("email", "unknown"),
            update_type="worksheet",
            hazop_id=hazop_study_id
        )
    
    return result


# ============================================================================
# ✅ NEW ENDPOINTS - Status Management
# ============================================================================

@router.patch("/override/{mapping_id}/status", response_model=HazardMappingResponse)
async def update_mapping_status(
    mapping_id: str,
    status_value: Literal["in_progress", "in_review", "completed"],
    db: AsyncIOMotorDatabase = Depends(get_db),
    current_user: dict = Depends(verify_supabase_token)
):
    """Update status of a hazard mapping"""
    service = HazardMappingService(db)
    
    mapping = await service.mapping_repo.get_by_id(mapping_id)
    if not mapping:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Mapping not found"
        )
    
    project_id = mapping.project_id
    hazop_study_id = mapping.hazop_study_id
    
    # Update status
    update_data = HazardMappingUpdate(status=status_value)
    result = await service.update_override(mapping_id, update_data)
    
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=current_user.get("email", "unknown"),
        update_type="worksheet",
        hazop_id=hazop_study_id
    )
    
    return result


# ============================================================================
# ✅ NEW ENDPOINTS - Comment Management
# ============================================================================

@router.post("/override/{mapping_id}/comments", response_model=HazardMappingResponse)
async def add_comment(
    mapping_id: str,
    comment: AddCommentRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
    current_user: dict = Depends(verify_supabase_token)
):
    """Add a comment to a hazard mapping"""
    service = HazardMappingService(db)
    
    mapping = await service.mapping_repo.get_by_id(mapping_id)
    if not mapping:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Mapping not found"
        )
    
    project_id = mapping.project_id
    hazop_study_id = mapping.hazop_study_id
    
    # Add comment
    result = await service.add_comment(mapping_id, comment)
    
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=current_user.get("email", "unknown"),
        update_type="worksheet",
        hazop_id=hazop_study_id
    )
    
    return result


@router.get("/override/{mapping_id}/comments", response_model=List[CommentResponse])
async def get_comments(
    mapping_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get all comments for a hazard mapping"""
    service = HazardMappingService(db)
    
    mapping = await service.mapping_repo.get_by_id(mapping_id)
    if not mapping:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Mapping not found"
        )
    
    return [
        CommentResponse(
            id=comment.id,
            user_id=comment.user_id,
            user_name=comment.user_name,
            text=comment.text,
            timestamp=comment.timestamp
        )
        for comment in mapping.comments
    ]