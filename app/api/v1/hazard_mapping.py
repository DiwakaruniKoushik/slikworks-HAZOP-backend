from fastapi import APIRouter, Depends, HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List
from app.deps import get_db
from app.services.hazard_mapping_service import HazardMappingService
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
    """
    Create a manual override for Function+Guideword → Hazards mapping
    
    This allows users to:
    - Reject AI suggestions and define their own hazards
    - Map specific hazards to Function+Guideword pairs
    - Add notes explaining their reasoning
    
    Once created, this override will be used instead of AI matching
    """
    service = HazardMappingService(db)
    return await service.create_override(mapping)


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
    """
    Update an existing manual override
    
    Can update:
    - hazard_ids: Change which hazards are mapped
    - notes: Update reasoning/notes
    """
    service = HazardMappingService(db)
    return await service.update_override(mapping_id, update_data)


@router.delete("/override/{hazop_study_id}/{function_id}/{guideword_id}")
async def delete_hazard_override(
    hazop_study_id: str,
    function_id: str,
    guideword_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Delete manual override for Function+Guideword pair
    
    After deletion, AI matching will be used again for this pair
    """
    service = HazardMappingService(db)
    return await service.delete_override(hazop_study_id, function_id, guideword_id)