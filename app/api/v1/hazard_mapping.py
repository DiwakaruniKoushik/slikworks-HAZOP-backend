from fastapi import APIRouter, Depends, HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List
from app.deps import get_db
from app.services.hazard_mapping_service import HazardMappingService
from app.utils.webhook_helper import trigger_hazop_update_webhook
from app.models.hazard_mapping import (
    HazardMappingCreate,
    HazardMappingUpdate,
    HazardMappingResponse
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
    
    # ✅ NEW: Trigger webhook
    await trigger_hazop_update_webhook(
        project_id=mapping.project_id,
        user_email=mapping.created_by,
        update_type="mapping"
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
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Update an existing manual override"""
    service = HazardMappingService(db)
    
    # ✅ Get mapping before update to find project_id
    mapping = await service.mapping_repo.get_by_id(mapping_id)
    project_id = mapping.project_id if mapping else None
    
    result = await service.update_override(mapping_id, update_data)
    
    # ✅ NEW: Trigger webhook
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email="system",
            update_type="mapping"
        )
    
    return result


@router.delete("/override/{hazop_study_id}/{function_id}/{guideword_id}")
async def delete_hazard_override(
    hazop_study_id: str,
    function_id: str,
    guideword_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Delete manual override for Function+Guideword pair"""
    service = HazardMappingService(db)
    
    # ✅ Get mapping before deleting
    mapping = await service.mapping_repo.get_by_function_guideword(
        hazop_study_id, function_id, guideword_id
    )
    project_id = mapping.project_id if mapping else None
    
    result = await service.delete_override(hazop_study_id, function_id, guideword_id)
    
    # ✅ NEW: Trigger webhook
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email="system",
            update_type="mapping"
        )
    
    return result