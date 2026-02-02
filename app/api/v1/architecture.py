from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List, Optional
import base64
from app.deps import get_db
from app.services.architecture_service import ArchitectureService
from app.models.architecture import (
    ArchitectureCreate,
    ArchitectureResponse
)
from app.utils.webhook_helper import trigger_hazop_update_webhook

router = APIRouter()

@router.post("/upload", response_model=ArchitectureResponse, status_code=status.HTTP_201_CREATED)
async def upload_architecture(
    project_id: str = Form(...),  
    hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Upload an architecture file"""
    # Read file content
    file_content = await file.read()
    file_size = len(file_content)
    
    # Convert to base64
    file_data_base64 = base64.b64encode(file_content).decode('utf-8')
    
    # Create architecture data
    architecture_data = ArchitectureCreate(
         project_id=project_id,
        hazop_study_id=hazop_study_id,
        filename=file.filename,
        file_type=file.content_type,
        file_size=file_size,
        uploaded_by=uploaded_by,
        file_data=file_data_base64,
        is_visible=False
    )
    
    service = ArchitectureService(db)
    result = await service.upload_architecture(architecture_data)
    await trigger_hazop_update_webhook(project_id=project_id, user_email=uploaded_by, update_type="architecture", hazop_id=hazop_study_id)
    return result

@router.get("/study/{hazop_study_id}", response_model=List[ArchitectureResponse])
async def get_study_architectures(
    hazop_study_id: str,
    include_file_data: bool = False,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get all architectures for a HAZOP study"""
    service = ArchitectureService(db)
    return await service.get_architectures_by_study(hazop_study_id, include_file_data)

@router.get("/{architecture_id}", response_model=ArchitectureResponse)
async def get_architecture(
    architecture_id: str,
    include_file_data: bool = True,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get a specific architecture with file data"""
    service = ArchitectureService(db)
    return await service.get_architecture(architecture_id, include_file_data)

@router.patch("/{architecture_id}/visibility", response_model=ArchitectureResponse)
async def toggle_architecture_visibility(
    architecture_id: str,
    is_visible: bool,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Toggle architecture visibility (show/hide)"""
    service = ArchitectureService(db)
    result=  await service.toggle_architecture_visibility(architecture_id, is_visible)

    architecture = await service.repo.get_by_id(architecture_id)
    if architecture:
        await trigger_hazop_update_webhook(
            project_id=architecture.project_id,
            user_email="system",  # Or get from auth header if available
            update_type="architecture",
            hazop_id=architecture.hazop_study_id
        )
    
    return result


@router.get("/study/{hazop_study_id}/visible", response_model=Optional[ArchitectureResponse])
async def get_visible_architecture(
    hazop_study_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get the currently visible architecture for a study"""
    service = ArchitectureService(db)
    return await service.get_visible_architecture(hazop_study_id)

@router.delete("/{architecture_id}")
async def delete_architecture(
    architecture_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Delete an architecture"""
    service = ArchitectureService(db)
     # ✅ Get architecture before deleting to trigger webhook
    architecture = await service.repo.get_by_id(architecture_id)
    project_id = architecture.project_id if architecture else None
    
    result = await service.delete_architecture(architecture_id)
    
    # ✅ NEW: Trigger webhook
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email="system",
            update_type="architecture",
            hazop_id=architecture.hazop_study_id
        )
    
    return result