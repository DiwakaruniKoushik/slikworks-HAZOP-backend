# app/api/v1/hazop.py

from fastapi import APIRouter, Depends, HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from bson import ObjectId
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field

from app.deps import get_db, get_mongo_user_id
from app.utils.webhook_helper import trigger_hazop_update_webhook

router = APIRouter()


# =============================================================================
# MODELS
# =============================================================================

class HAZOPCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    origin: Optional[str] = None # "requirements" | None

class HAZOPUpdate(BaseModel):
    name:   Optional[str] = Field(None, min_length=1, max_length=200)
    status: Optional[str] = Field(None, pattern="^(draft|in_progress|in_review|completed)$")

class HAZOPResponse(BaseModel):
    id:        str
    projectId: str
    name:      str
    status:    str
    version:   int
    createdAt: str
    updatedAt: str

class HAZOPListItem(BaseModel):
    id:        str
    name:      str
    status:    str
    version:   int
    updatedAt: str


# =============================================================================
# HELPERS
# =============================================================================

async def _get_user_email(mongo_user_id: str, db: AsyncIOMotorDatabase) -> str:
    """Resolve a MongoDB user ID to an email address, falling back to the ID itself."""
    try:
        user = await db.users.find_one({"_id": ObjectId(mongo_user_id)})
        if user and "email" in user:
            return user["email"]
    except Exception:
        pass
    return mongo_user_id

def _hazop_response(doc: dict) -> HAZOPResponse:
    return HAZOPResponse(
        id        = str(doc["_id"]),
        projectId = doc["project_id"],
        name      = doc["name"],
        status    = doc.get("status", "draft"),
        version   = doc.get("version", 1),
        createdAt = doc["created_at"],
        updatedAt = doc["updated_at"],
    )


# =============================================================================
# CRUD ENDPOINTS
# =============================================================================

@router.post("/projects/{project_id}/hazop", response_model=HAZOPResponse)
async def create_hazop_study(
    project_id:    str,
    data:          HAZOPCreate,
    mongo_user_id: str                  = Depends(get_mongo_user_id),
    db:            AsyncIOMotorDatabase = Depends(get_db),
):
    if not await db.projects.find_one({"_id": ObjectId(project_id)}):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    now = datetime.utcnow().isoformat()
    doc = {
        "project_id":  project_id,
        "name":        data.name,
        "architecture": {"diagrams": []},
        "dataSetup":   {"functions": [], "guidewords": [], "hazards": []},
        "worksheet":   {"generated": False},
        "status":      "draft",
        "version":     1,
        "created_at":  now,
        "updated_at":  now,
        "created_by":  mongo_user_id,
        "origin": data.origin or "manual",
    }

    result   = await db.hazop_studies.insert_one(doc)
    hazop_id = str(result.inserted_id)

    user_email = await _get_user_email(mongo_user_id, db)
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=user_email, update_type="general", hazop_id=hazop_id
    )

    return HAZOPResponse(
        id=hazop_id, projectId=project_id, name=data.name,
        status="draft", version=1, createdAt=now, updatedAt=now,
    )


@router.get("/projects/{project_id}/hazop", response_model=List[HAZOPListItem])
async def list_hazop_studies(
    project_id:    str,
    mongo_user_id: str                  = Depends(get_mongo_user_id),
    db:            AsyncIOMotorDatabase = Depends(get_db),
):
    if not await db.projects.find_one({"_id": ObjectId(project_id)}):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    cursor = db.hazop_studies.find({
        "project_id": project_id,
        "$or": [
            {"origin": {"$exists": False}},
            {"origin": None},
            {"origin": "manual"},
        ],
        }).sort("updated_at", -1)
    return [
        HAZOPListItem(
            id        = str(doc["_id"]),
            name      = doc["name"],
            status    = doc.get("status", "draft"),
            version   = doc.get("version", 1),
            updatedAt = doc["updated_at"],
        )
        async for doc in cursor
    ]


@router.get("/hazop/{hazop_id}", response_model=dict)
async def get_hazop_study(
    hazop_id:      str,
    mongo_user_id: str                  = Depends(get_mongo_user_id),
    db:            AsyncIOMotorDatabase = Depends(get_db),
):
    hazop = await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)})
    if not hazop:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="HAZOP study not found")

    # ── Architecture diagrams ─────────────────────────────────────────────────
    arch_cursor = db.architectures.find({"hazop_study_id": hazop_id}).sort("uploaded_at", -1)
    diagrams    = [
        {
            "id":           str(a["_id"]),
            "projectId":    a["project_id"],
            "hazopStudyId": a["hazop_study_id"],
            "filename":     a["filename"],
            "fileType":     a["file_type"],
            "fileSize":     a["file_size"],
            "uploadedBy":   a["uploaded_by"],
            "isVisible":    a.get("is_visible", False),
            "uploadedAt":   a["uploaded_at"],
            "updatedAt":    a.get("updated_at", a["uploaded_at"]),
        }
        async for a in arch_cursor
    ]

    # Keep only the most recent diagram; prune older duplicates
    if len(diagrams) > 1:
        for old in diagrams[1:]:
            await db.architectures.delete_one({"_id": ObjectId(old["id"])})
        diagrams = [diagrams[0]]

    # ── Functions ─────────────────────────────────────────────────────────────
    functions = [
        {
            "id":           str(f["_id"]),
            "projectId":    f["project_id"],
            "hazopStudyId": f["hazop_study_id"],
            "functionId":   f["function_id"],
            "name":         f["name"],
            "description":  f.get("description"),
            "order":        f.get("order", 0),
            "uploadMethod": f.get("upload_method", "manual"),
            "uploadedBy":   f.get("uploaded_by"),
            "createdAt":    f["created_at"],
            "updatedAt":    f["updated_at"],
        }
        async for f in db.hazop_functions.find({"hazop_study_id": hazop_id}).sort("order", 1)
    ]

    # ── Guidewords ────────────────────────────────────────────────────────────
    guidewords = [
        {
            "id":           str(g["_id"]),
            "projectId":    g["project_id"],
            "hazopStudyId": g["hazop_study_id"],
            "guidewordId":  g["guideword_id"],
            "name":         g["name"],
            "description":  g.get("description"),
            "order":        g.get("order", 0),
            "uploadMethod": g.get("upload_method", "manual"),
            "uploadedBy":   g.get("uploaded_by"),
            "createdAt":    g["created_at"],
            "updatedAt":    g["updated_at"],
        }
        async for g in db.hazop_guidewords.find({"hazop_study_id": hazop_id}).sort("order", 1)
    ]

    # ── Hazards ───────────────────────────────────────────────────────────────
    hazards = [
        {
            "id":           str(h["_id"]),
            "projectId":    h["project_id"],
            "hazopStudyId": h["hazop_study_id"],
            "hazardId":     h["hazard_id"],
            "name":         h["name"],
            "description":  h.get("description"),
            "severity":     h.get("severity"),
            "order":        h.get("order", 0),
            "uploadMethod": h.get("upload_method", "manual"),
            "uploadedBy":   h.get("uploaded_by"),
            "createdAt":    h["created_at"],
            "updatedAt":    h["updated_at"],
        }
        async for h in db.hazop_hazards.find({"hazop_study_id": hazop_id}).sort("order", 1)
    ]

    return {
        "id":        str(hazop["_id"]),
        "projectId": hazop["project_id"],
        "name":      hazop["name"],
        "architecture": {
            "diagrams":        diagrams,
            "visibleDiagramId": diagrams[0]["id"] if diagrams else None,
        },
        "dataSetup": {
            "functions":  functions,
            "guidewords": guidewords,
            "hazards":    hazards,
        },
        "worksheet": hazop.get("worksheet", {"generated": False}),
        "status":    hazop.get("status", "draft"),
        "version":   hazop.get("version", 1),
        "createdAt": hazop["created_at"],
        "updatedAt": hazop["updated_at"],
    }


@router.patch("/hazop/{hazop_id}", response_model=HAZOPResponse)
async def update_hazop_study(
    hazop_id:      str,
    data:          HAZOPUpdate,
    mongo_user_id: str                  = Depends(get_mongo_user_id),
    db:            AsyncIOMotorDatabase = Depends(get_db),
):
    if not await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)}):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="HAZOP study not found")

    updates = {"updated_at": datetime.utcnow().isoformat()}
    if data.name   is not None: updates["name"]   = data.name
    if data.status is not None: updates["status"] = data.status

    await db.hazop_studies.update_one({"_id": ObjectId(hazop_id)}, {"$set": updates})
    return _hazop_response(await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)}))


@router.delete("/hazop/{hazop_id}")
async def delete_hazop_study(
    hazop_id:      str,
    mongo_user_id: str                  = Depends(get_mongo_user_id),
    db:            AsyncIOMotorDatabase = Depends(get_db),
):
    hazop = await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)})
    if not hazop:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="HAZOP study not found")

    project_id = hazop["project_id"]
    user_email = await _get_user_email(mongo_user_id, db)

    # Cascade delete all study-related data
    for collection in (
        db.hazop_functions,
        db.hazop_guidewords,
        db.hazop_hazards,
        db.hazop_architecture,
        db.hazop_hazard_mappings,
    ):
        await collection.delete_many({"hazop_study_id": hazop_id})

    await db.hazop_studies.delete_one({"_id": ObjectId(hazop_id)})

    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=user_email, update_type="general", hazop_id=hazop_id
    )

    return {"success": True, "message": "HAZOP study deleted successfully"}


@router.patch("/hazop/{hazop_id}/rename", response_model=HAZOPResponse)
async def rename_hazop_study(
    hazop_id:      str,
    data:          HAZOPCreate,
    mongo_user_id: str                  = Depends(get_mongo_user_id),
    db:            AsyncIOMotorDatabase = Depends(get_db),
):
    if not await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)}):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="HAZOP study not found")

    await db.hazop_studies.update_one(
        {"_id": ObjectId(hazop_id)},
        {"$set": {"name": data.name, "updated_at": datetime.utcnow().isoformat()}},
    )
    updated    = await db.hazop_studies.find_one({"_id": ObjectId(hazop_id)})
    user_email = await _get_user_email(mongo_user_id, db)

    await trigger_hazop_update_webhook(
        project_id=updated["project_id"], user_email=user_email,
        update_type="general", hazop_id=hazop_id,
    )

    return _hazop_response(updated)