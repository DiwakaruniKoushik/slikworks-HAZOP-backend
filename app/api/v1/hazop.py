# app/api/v1/hazop.py

"""
HAZOP Study CRUD Operations Router

Handles creation, retrieval, update, and deletion of HAZOP studies.
Follows the same pattern as FMEDA endpoints.

✅ NOW WITH: Real-time webhook integration for all CRUD operations
"""

from fastapi import APIRouter, Depends, HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from bson import ObjectId
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field

from app.deps import get_db, get_mongo_user_id
from app.utils.webhook_helper import trigger_hazop_update_webhook  # ✅ ADD THIS

router = APIRouter()

# ============================================================================
# PYDANTIC MODELS
# ============================================================================

class HAZOPCreate(BaseModel):
    """Request body for creating a HAZOP study"""
    name: str = Field(..., min_length=1, max_length=200)

class HAZOPUpdate(BaseModel):
    """Request body for updating a HAZOP study"""
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    status: Optional[str] = Field(None, pattern="^(draft|in_progress|in_review|completed)$")

class HAZOPResponse(BaseModel):
    """Response model for HAZOP study"""
    id: str
    projectId: str
    name: str
    status: str
    version: int
    createdAt: str
    updatedAt: str

class HAZOPListItem(BaseModel):
    """Lightweight HAZOP study for list view"""
    id: str
    name: str
    status: str
    version: int
    updatedAt: str

# ============================================================================
# HELPER FUNCTION TO GET USER EMAIL
# ============================================================================

async def get_user_email(mongo_user_id: str, db: AsyncIOMotorDatabase) -> str:
    """
    Get user email from MongoDB user ID
    Falls back to mongo_user_id if user not found
    """
    try:
        user = await db.users.find_one({"_id": ObjectId(mongo_user_id)})
        if user and "email" in user:
            return user["email"]
    except:
        pass
    return mongo_user_id

# ============================================================================
# CRUD ENDPOINTS
# ============================================================================

@router.post("/projects/{project_id}/hazop", response_model=HAZOPResponse)
async def create_hazop_study(
    project_id: str,
    data: HAZOPCreate,
    mongo_user_id: str = Depends(get_mongo_user_id),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Create a new HAZOP study for a project.
    
    A project can have multiple HAZOP studies (like FMEDA).
    """
    
    # Verify project exists
    project = await db.projects.find_one({"_id": ObjectId(project_id)})
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found"
        )
    
    # Create HAZOP document
    now = datetime.utcnow().isoformat()
    
    hazop_doc = {
        "project_id": project_id,
        "name": data.name,
        "architecture": {
            "diagrams": []
        },
        "dataSetup": {
            "functions": [],
            "guidewords": [],
            "hazards": []
        },
        "worksheet": {
            "generated": False
        },
        "status": "draft",
        "version": 1,
        "created_at": now,
        "updated_at": now,
        "created_by": mongo_user_id
    }
    
    result = await db.hazop_studies.insert_one(hazop_doc)
    hazop_id = str(result.inserted_id)
    
    # ✅ NEW: Trigger webhook for real-time updates
    user_email = await get_user_email(mongo_user_id, db)
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=user_email,
        update_type="general",
        hazop_id=hazop_id
    )
    
    # Return created HAZOP
    return HAZOPResponse(
        id=hazop_id,
        projectId=project_id,
        name=data.name,
        status="draft",
        version=1,
        createdAt=now,
        updatedAt=now
    )


@router.get("/projects/{project_id}/hazop", response_model=List[HAZOPListItem])
async def list_hazop_studies(
    project_id: str,
    mongo_user_id: str = Depends(get_mongo_user_id),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    List all HAZOP studies for a project.
    """
    # Verify project exists
    project = await db.projects.find_one({"_id": ObjectId(project_id)})
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found"
        )
    
    # Find all HAZOP studies for this project
    cursor = db.hazop_studies.find(
        {"project_id": project_id}
    ).sort("updated_at", -1)  # Most recent first
    
    hazops = []
    async for doc in cursor:
        hazops.append(HAZOPListItem(
            id=str(doc["_id"]),
            name=doc["name"],
            status=doc.get("status", "draft"),
            version=doc.get("version", 1),
            updatedAt=doc["updated_at"]
        ))
    
    return hazops


@router.get("/hazop/{hazop_id}", response_model=dict)
async def get_hazop_study(
    hazop_id: str,
    mongo_user_id: str = Depends(get_mongo_user_id),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Get a specific HAZOP study by ID.
    Returns complete HAZOP data including architecture, dataSetup, and worksheet.
    
    ✅ CRITICAL: Fetches actual data from their respective collections
    """
    
    # Find HAZOP study
    hazop = await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)})
    
    if not hazop:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="HAZOP study not found"
        )
    
    print(f"🔍 GET HAZOP: {hazop_id}")
    
    # ✅ Fetch architecture diagrams from architectures collection
    print(f"🔍 Querying architectures collection...")
    architecture_diagrams = []
    arch_cursor = db.architectures.find(
        {"hazop_study_id": hazop_id}
    ).sort("uploaded_at", -1)
    
    async for arch in arch_cursor:
        architecture_diagrams.append({
            "id": str(arch["_id"]),
            "projectId": arch["project_id"],
            "hazopStudyId": arch["hazop_study_id"],
            "filename": arch["filename"],
            "fileType": arch["file_type"],
            "fileSize": arch["file_size"],
            "uploadedBy": arch["uploaded_by"],
            "isVisible": arch.get("is_visible", False),
            "uploadedAt": arch["uploaded_at"],
            "updatedAt": arch.get("updated_at", arch["uploaded_at"]),
        })
    
    if len(architecture_diagrams) > 1:
        latest = architecture_diagrams[0]
        for old_diagram in architecture_diagrams[1:]:
            await db.architectures.delete_one({"_id": ObjectId(old_diagram["id"])})
        architecture_diagrams = [latest]
    
    print(f"📊 Architecture: {len(architecture_diagrams)} diagram(s)")
    
    # ✅ NEW: Fetch functions from hazop_functions collection
    print(f"🔍 Querying hazop_functions collection...")
    functions = []
    func_cursor = db.hazop_functions.find(
        {"hazop_study_id": hazop_id}
    ).sort("order", 1)
    
    async for func in func_cursor:
        functions.append({
            "id": str(func["_id"]),
            "projectId": func["project_id"],
            "hazopStudyId": func["hazop_study_id"],
            "functionId": func["function_id"],
            "name": func["name"],
            "description": func.get("description"),
            "order": func.get("order", 0),
            "uploadMethod": func.get("upload_method", "manual"),
            "uploadedBy": func.get("uploaded_by"),
            "createdAt": func["created_at"],
            "updatedAt": func["updated_at"],
        })
    
    print(f"📊 Functions: {len(functions)}")
    
    # ✅ NEW: Fetch guidewords from hazop_guidewords collection
    print(f"🔍 Querying hazop_guidewords collection...")
    guidewords = []
    gw_cursor = db.hazop_guidewords.find(
        {"hazop_study_id": hazop_id}
    ).sort("order", 1)
    
    async for gw in gw_cursor:
        guidewords.append({
            "id": str(gw["_id"]),
            "projectId": gw["project_id"],
            "hazopStudyId": gw["hazop_study_id"],
            "guidewordId": gw["guideword_id"],
            "name": gw["name"],
            "description": gw.get("description"),
            "order": gw.get("order", 0),
            "uploadMethod": gw.get("upload_method", "manual"),
            "uploadedBy": gw.get("uploaded_by"),
            "createdAt": gw["created_at"],
            "updatedAt": gw["updated_at"],
        })
    
    print(f"📊 Guidewords: {len(guidewords)}")
    
    # ✅ NEW: Fetch hazards from hazop_hazards collection
    print(f"🔍 Querying hazop_hazards collection...")
    hazards = []
    hazard_cursor = db.hazop_hazards.find(
        {"hazop_study_id": hazop_id}
    ).sort("order", 1)
    
    async for h in hazard_cursor:
        hazards.append({
            "id": str(h["_id"]),
            "projectId": h["project_id"],
            "hazopStudyId": h["hazop_study_id"],
            "hazardId": h["hazard_id"],
            "name": h["name"],
            "description": h.get("description"),
            "severity": h.get("severity"),
            "order": h.get("order", 0),
            "uploadMethod": h.get("upload_method", "manual"),
            "uploadedBy": h.get("uploaded_by"),
            "createdAt": h["created_at"],
            "updatedAt": h["updated_at"],
        })
    
    print(f"📊 Hazards: {len(hazards)}")
    
    # Return complete HAZOP data with actual data from collections
    return {
        "id": str(hazop["_id"]),
        "projectId": hazop["project_id"],
        "name": hazop["name"],
        "architecture": {
            "diagrams": architecture_diagrams,
            "visibleDiagramId": architecture_diagrams[0]["id"] if architecture_diagrams else None,
        },
        "dataSetup": {
            "functions": functions,      # ✅ Actual functions from DB
            "guidewords": guidewords,    # ✅ Actual guidewords from DB
            "hazards": hazards,          # ✅ Actual hazards from DB
        },
        "worksheet": hazop.get("worksheet", {"generated": False}),
        "status": hazop.get("status", "draft"),
        "version": hazop.get("version", 1),
        "createdAt": hazop["created_at"],
        "updatedAt": hazop["updated_at"]
    }

@router.patch("/hazop/{hazop_id}", response_model=HAZOPResponse)
async def update_hazop_study(
    hazop_id: str,
    data: HAZOPUpdate,
    mongo_user_id: str = Depends(get_mongo_user_id),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Update HAZOP study metadata (name, status).
    """
    
    # Find HAZOP study
    hazop = await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)})
    
    if not hazop:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="HAZOP study not found"
        )
    
    # Build update dictionary
    updates = {
        "updated_at": datetime.utcnow().isoformat()
    }
    
    if data.name is not None:
        updates["name"] = data.name
    
    if data.status is not None:
        updates["status"] = data.status
    
    # Update document
    await db.hazop_studies.update_one(
        {"_id": ObjectId(hazop_id)},
        {"$set": updates}
    )
    
    # Fetch updated document
    updated_hazop = await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)})
    
    # ✅ NEW: Trigger webhook for real-time updates
    # user_email = await get_user_email(mongo_user_id, db)
    # await trigger_hazop_update_webhook(
    #     project_id=updated_hazop["project_id"],
    #     user_email=user_email,
    #     update_type="general",
    #     hazop_id=hazop_id
    # )
    
    return HAZOPResponse(
        id=str(updated_hazop["_id"]),
        projectId=updated_hazop["project_id"],
        name=updated_hazop["name"],
        status=updated_hazop.get("status", "draft"),
        version=updated_hazop.get("version", 1),
        createdAt=updated_hazop["created_at"],
        updatedAt=updated_hazop["updated_at"]
    )


@router.delete("/hazop/{hazop_id}")
async def delete_hazop_study(
    hazop_id: str,
    mongo_user_id: str = Depends(get_mongo_user_id),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Delete a HAZOP study and all its associated data.
    
    This will delete:
    - The HAZOP study document
    - All functions, guidewords, hazards
    - All architecture diagrams
    - All hazard mappings (manual overrides)
    """
    
    # Find HAZOP study
    hazop = await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)})
    
    if not hazop:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="HAZOP study not found"
        )
    
    # ✅ Store project_id and get user email before deleting
    project_id = hazop["project_id"]
    user_email = await get_user_email(mongo_user_id, db)
    
    # Delete all related data
    # Note: MongoDB doesn't have foreign keys, so we manually cascade delete
    
    # Delete functions
    await db.hazop_functions.delete_many({"hazop_study_id": hazop_id})
    
    # Delete guidewords
    await db.hazop_guidewords.delete_many({"hazop_study_id": hazop_id})
    
    # Delete hazards
    await db.hazop_hazards.delete_many({"hazop_study_id": hazop_id})
    
    # Delete architecture diagrams
    await db.hazop_architecture.delete_many({"hazop_study_id": hazop_id})
    
    # Delete hazard mappings (manual overrides)
    await db.hazop_hazard_mappings.delete_many({"hazop_study_id": hazop_id})
    
    # Delete the HAZOP study itself
    await db.hazop_studies.delete_one({"_id": ObjectId(hazop_id)})
    
    # ✅ NEW: Trigger webhook for real-time updates
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=user_email,
        update_type="general",
        hazop_id=hazop_id
    )
    
    return {"success": True, "message": "HAZOP study deleted successfully"}

@router.patch("/hazop/{hazop_id}/rename", response_model=HAZOPResponse)
async def rename_hazop_study(
    hazop_id: str,
    data: HAZOPCreate,  # Just needs the name
    mongo_user_id: str = Depends(get_mongo_user_id),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """
    Rename a HAZOP study (user-initiated action).
    
    ✅ TRIGGERS WEBHOOK - Unlike the PATCH /hazop/{id} used by autosave
    """
    
    # Find HAZOP study
    hazop = await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)})
    
    if not hazop:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="HAZOP study not found"
        )
    
    # Update name
    updates = {
        "name": data.name,
        "updated_at": datetime.utcnow().isoformat()
    }
    
    await db.hazop_studies.update_one(
        {"_id": ObjectId(hazop_id)},
        {"$set": updates}
    )
    
    # Fetch updated document
    updated_hazop = await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)})
    
    # ✅ Trigger webhook for real-time updates
    user_email = await get_user_email(mongo_user_id, db)
    await trigger_hazop_update_webhook(
        project_id=updated_hazop["project_id"],
        user_email=user_email,
        update_type="general",
        hazop_id=hazop_id
    )
    
    return HAZOPResponse(
        id=str(updated_hazop["_id"]),
        projectId=updated_hazop["project_id"],
        name=updated_hazop["name"],
        status=updated_hazop.get("status", "draft"),
        version=updated_hazop.get("version", 1),
        createdAt=updated_hazop["created_at"],
        updatedAt=updated_hazop["updated_at"]
    )