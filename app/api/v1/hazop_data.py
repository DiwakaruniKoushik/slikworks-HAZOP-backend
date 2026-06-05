# app/api/v1/hazop_data.py

from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form, Query
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List, Optional, Dict, Any
import base64
import asyncio
import json
import os
import re
from pydantic import BaseModel, ConfigDict, Field
from pathlib import Path
from bson import ObjectId
from app.config import settings
from app.deps import get_db
from app.services.hazop_data_service import HazopDataService
from app.services.upload_processors import ExcelProcessor, ImageProcessor, ManualProcessor
from app.models.hazop_data import (
    FunctionCreate,  FunctionResponse,  FunctionUpdate,
    GuidewordCreate, GuidewordResponse, GuidewordUpdate,
    HazardCreate,    HazardResponse,    HazardUpdate,
    BulkUploadResponse, InbuiltHazardCreate, InbuiltHazardUpdate, _serialize_inbuilt_hazard,
)
from app.utils.webhook_helper import trigger_hazop_update_webhook
from app.services.semantic_matching_singleton import get_semantic_service

router = APIRouter()


# =============================================================================
# REQUEST MODELS
# =============================================================================

class FunctionsManualRequest(BaseModel):
    project_id:     str = Field(alias="projectId")
    hazop_study_id: str = Field(alias="hazopStudyId")
    uploaded_by:    str = Field(alias="uploadedBy")
    functions:      List[FunctionCreate]
    model_config = ConfigDict(populate_by_name=True)

class GuidewordsManualRequest(BaseModel):
    project_id:     str = Field(alias="projectId")
    hazop_study_id: str = Field(alias="hazopStudyId")
    uploaded_by:    str = Field(alias="uploadedBy")
    guidewords:     List[GuidewordCreate]
    model_config = ConfigDict(populate_by_name=True)

class HazardsManualRequest(BaseModel):
    project_id:     str = Field(alias="projectId")
    hazop_study_id: str = Field(alias="hazopStudyId")
    uploaded_by:    str = Field(alias="uploadedBy")
    hazards:        List[HazardCreate]
    model_config = ConfigDict(populate_by_name=True)


# =============================================================================
# HELPERS
# =============================================================================

async def _get_user_email(user_id: str, db: AsyncIOMotorDatabase) -> str:
    """
    Resolve a MongoDB user ID to an email address.
    Falls back to the raw value if lookup fails or the value is already an email.
    """
    try:
        user = await db.users.find_one({"_id": ObjectId(user_id)})
        if user and "email" in user:
            return user["email"]
    except Exception:
        pass
    return user_id


async def _process_excel(
    file: UploadFile,
    data_type: str,
    hazop_study_id: str,
) -> List[Any]:
    """Parse and validate an Excel upload, returning validated Pydantic models."""
    if not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File must be an Excel file")
    processor = ExcelProcessor()
    items = await processor.process_excel(await file.read(), data_type, hazop_study_id)
    return processor.validate_excel_data(items, data_type)


async def _process_image(
    file: UploadFile,
    data_type: str,
    hazop_study_id: str,
) -> List[Any]:
    """OCR-extract and validate data from an image upload."""
    if not file.content_type.startswith("image/"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File must be an image")
    image_b64 = base64.b64encode(await file.read()).decode("utf-8")
    items = await ImageProcessor().process_image(image_b64, file.content_type, data_type, hazop_study_id)
    return ExcelProcessor().validate_excel_data(items, data_type)


async def _clear_embedding_cache(db: AsyncIOMotorDatabase, entity_type: str, *entity_ids: Optional[str]):
    """Silently clear embedding cache entries for the given entity IDs."""
    try:
        svc = await get_semantic_service(db)
        for eid in entity_ids:
            if eid:
                svc.clear_cache_for_entity(entity_type, eid)
    except Exception as e:
        print(f"⚠️ Failed to clear embedding cache: {e}")


async def _cascade_delete_mappings(
    db: AsyncIOMotorDatabase,
    hazop_study_id: str,
    filter_field: str,
    filter_value: str,
) -> int:
    """
    Delete all mappings where the given field matches the given value.
    Returns the number of mappings deleted.
    """
    from app.repos.hazard_mapping_repo import HazardMappingRepository
    mapping_repo = HazardMappingRepository(db)
    all_mappings = await mapping_repo.get_by_study_id(hazop_study_id)
    to_delete    = [m for m in all_mappings if getattr(m, filter_field) == filter_value]

    if not to_delete:
        return 0

    results = await asyncio.gather(*[
        mapping_repo.delete_by_function_guideword(hazop_study_id, m.function_id, m.guideword_id)
        for m in to_delete
    ], return_exceptions=True)
    return sum(1 for r in results if r is True)


@router.delete("/functions/study/{hazop_study_id}/seeded")
async def delete_seeded_functions(
    hazop_study_id: str,
    db:             AsyncIOMotorDatabase = Depends(get_db),
):
    """Delete all manually-seeded functions for a study (upload_method=manual, origin=requirements)."""
    result = await db.hazop_functions.delete_many({
        "hazop_study_id": hazop_study_id,
        "upload_method":  "manual",
    })
    return {"deleted": result.deleted_count}


@router.delete("/hazards/study/{hazop_study_id}/seeded")
async def delete_seeded_hazards(
    hazop_study_id: str,
    db:             AsyncIOMotorDatabase = Depends(get_db),
):
    """Delete all manually-seeded hazards for a study (upload_method=manual)."""
    result = await db.hazop_hazards.delete_many({
        "hazop_study_id": hazop_study_id,
        "upload_method":  "manual",
    })
    return {"deleted": result.deleted_count}

# =============================================================================
# FUNCTIONS
# =============================================================================

@router.post("/functions/manual", response_model=BulkUploadResponse)
async def create_functions_manual(
    data: FunctionsManualRequest,
    db:   AsyncIOMotorDatabase = Depends(get_db),
):
    validated   = ManualProcessor().process_manual_data(
        [f.model_dump() for f in data.functions], "functions", data.hazop_study_id
    )
    result      = await HazopDataService(db).create_functions_bulk(
        validated, "manual", data.uploaded_by, data.project_id, data.hazop_study_id
    )
    created_ids = [item["id"] for item in result.items if "id" in item]
    user_email  = await _get_user_email(data.uploaded_by, db)
    await trigger_hazop_update_webhook(
        project_id=data.project_id, user_email=user_email,
        update_type="data_setup", hazop_id=data.hazop_study_id,
        metadata={"changeType": "function_add", "functionIds": created_ids},
    )
    return result


@router.post("/functions/excel", response_model=BulkUploadResponse)
async def create_functions_excel(
    project_id:     str                  = Form(...),
    hazop_study_id: str                  = Form(...),
    uploaded_by:    str                  = Form(...),
    file:           UploadFile           = File(...),
    db:             AsyncIOMotorDatabase = Depends(get_db),
):
    validated   = await _process_excel(file, "functions", hazop_study_id)
    result      = await HazopDataService(db).create_functions_bulk(
        validated, "excel", uploaded_by, project_id, hazop_study_id
    )
    created_ids = [item["id"] for item in result.items if "id" in item]
    user_email  = await _get_user_email(uploaded_by, db)
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=user_email,
        update_type="data_setup", hazop_id=hazop_study_id,
        metadata={"changeType": "function_add", "functionIds": created_ids},
    )
    return result


@router.post("/functions/image", response_model=BulkUploadResponse)
async def create_functions_image(
    project_id:     str                  = Form(...),
    hazop_study_id: str                  = Form(...),
    uploaded_by:    str                  = Form(...),
    file:           UploadFile           = File(...),
    db:             AsyncIOMotorDatabase = Depends(get_db),
):
    validated   = await _process_image(file, "functions", hazop_study_id)
    result      = await HazopDataService(db).create_functions_bulk(
        validated, "image", uploaded_by, project_id, hazop_study_id
    )
    created_ids = [item["id"] for item in result.items if "id" in item]
    user_email  = await _get_user_email(uploaded_by, db)
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=user_email,
        update_type="data_setup", hazop_id=hazop_study_id,
        metadata={"changeType": "function_add", "functionIds": created_ids},
    )
    return result


@router.get("/functions/study/{hazop_study_id}", response_model=List[FunctionResponse])
async def get_functions_by_study(hazop_study_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    return await HazopDataService(db).get_functions_by_study(hazop_study_id)


@router.get("/functions/{function_id}", response_model=FunctionResponse)
async def get_function(function_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    svc      = HazopDataService(db)
    function = await svc.function_repo.get_by_id(function_id)
    if not function:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")
    return svc._function_to_response(function)


@router.patch("/functions/{function_id}", response_model=FunctionResponse)
async def update_function(
    function_id: str,
    update_data: FunctionUpdate,
    updated_by:  str                  = Query(default="system"),
    db:          AsyncIOMotorDatabase = Depends(get_db),
):
    svc      = HazopDataService(db)
    function = await svc.function_repo.get_by_id(function_id)
    result   = await svc.update_function(function_id, update_data)

    await _clear_embedding_cache(
        db, "function",
        function.function_id if function else None,
        update_data.function_id if update_data.function_id != (function.function_id if function else None) else None,
    )

    if function:
        is_name_changing = (
            update_data.name is not None and update_data.name != function.name
        )

        # If the name changed, find all non-manual mappings for this function
        # so the frontend knows which combos need regeneration
        affected_combos = []
        if is_name_changing:
            from app.repos.hazard_mapping_repo import HazardMappingRepository
            from app.repos.hazop_data_repo import GuidewordRepository
            mapping_repo = HazardMappingRepository(db)
            gw_repo      = GuidewordRepository(db)
            all_mappings = await mapping_repo.get_by_study_id(function.hazop_study_id)

            for mapping in all_mappings:
                if mapping.function_id != function_id:
                    continue
                # Only flag semantic/AI mappings — manual ones don't need regeneration
                first_key     = mapping.hazard_metadata and list(mapping.hazard_metadata.keys())[0]
                override_type = (
                    mapping.hazard_metadata[first_key].override_type
                    if first_key and mapping.hazard_metadata
                    else None
                )
                if override_type in ("semantic", "ai_model", "llm_matching"):
                    affected_combos.append({
                        "functionId":  str(mapping.function_id),
                        "guidewordId": str(mapping.guideword_id),
                    })

        await trigger_hazop_update_webhook(
            project_id=function.project_id, user_email=updated_by,
            update_type="data_setup", hazop_id=function.hazop_study_id,
            metadata={
                "changeType":     "function_edit" if is_name_changing else "function_update",
                "functionId":     function_id,
                "affectedCombos": affected_combos,
            },
        )
    return result


@router.delete("/functions/{function_id}")
async def delete_function(
    function_id: str,
    updated_by:  str                  = Query(default="system"),
    db:          AsyncIOMotorDatabase = Depends(get_db),
):
    svc      = HazopDataService(db)
    function = await svc.function_repo.get_by_id(function_id)

    deleted_count = 0
    if function:
        deleted_count = await _cascade_delete_mappings(
            db, function.hazop_study_id, "function_id", function_id
        )

    result = await svc.delete_function(function_id)
    await _clear_embedding_cache(db, "function", function.function_id if function else None)

    if function:
        await trigger_hazop_update_webhook(
            project_id=function.project_id, user_email=updated_by,
            update_type="data_setup", hazop_id=function.hazop_study_id,
        )
        if deleted_count > 0:
            await trigger_hazop_update_webhook(
                project_id=function.project_id, user_email=updated_by,
                update_type="worksheet", hazop_id=function.hazop_study_id,
            )
    return result


# =============================================================================
# GUIDEWORDS
# =============================================================================

@router.post("/guidewords/manual", response_model=BulkUploadResponse)
async def create_guidewords_manual(
    data: GuidewordsManualRequest,
    db:   AsyncIOMotorDatabase = Depends(get_db),
):
    validated  = ManualProcessor().process_manual_data(
        [g.model_dump() for g in data.guidewords], "guidewords", data.hazop_study_id
    )
    result     = await HazopDataService(db).create_guidewords_bulk(
        validated, "manual", data.uploaded_by, data.project_id, data.hazop_study_id
    )
    user_email = await _get_user_email(data.uploaded_by, db)
    await trigger_hazop_update_webhook(
        project_id=data.project_id, user_email=user_email,
        update_type="data_setup", hazop_id=data.hazop_study_id,
    )
    return result


@router.post("/guidewords/excel", response_model=BulkUploadResponse)
async def create_guidewords_excel(
    project_id:     str                  = Form(...),
    hazop_study_id: str                  = Form(...),
    uploaded_by:    str                  = Form(...),
    file:           UploadFile           = File(...),
    db:             AsyncIOMotorDatabase = Depends(get_db),
):
    validated  = await _process_excel(file, "guidewords", hazop_study_id)
    result     = await HazopDataService(db).create_guidewords_bulk(
        validated, "excel", uploaded_by, project_id, hazop_study_id
    )
    user_email = await _get_user_email(uploaded_by, db)
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=user_email,
        update_type="data_setup", hazop_id=hazop_study_id,
    )
    return result


@router.post("/guidewords/image", response_model=BulkUploadResponse)
async def create_guidewords_image(
    project_id:     str                  = Form(...),
    hazop_study_id: str                  = Form(...),
    uploaded_by:    str                  = Form(...),
    file:           UploadFile           = File(...),
    db:             AsyncIOMotorDatabase = Depends(get_db),
):
    validated  = await _process_image(file, "guidewords", hazop_study_id)
    result     = await HazopDataService(db).create_guidewords_bulk(
        validated, "image", uploaded_by, project_id, hazop_study_id
    )
    user_email = await _get_user_email(uploaded_by, db)
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=user_email,
        update_type="data_setup", hazop_id=hazop_study_id,
    )
    return result


@router.get("/guidewords/study/{hazop_study_id}", response_model=List[GuidewordResponse])
async def get_guidewords_by_study(hazop_study_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    return await HazopDataService(db).get_guidewords_by_study(hazop_study_id)


@router.get("/guidewords/{guideword_id}", response_model=GuidewordResponse)
async def get_guideword(guideword_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    svc       = HazopDataService(db)
    guideword = await svc.guideword_repo.get_by_id(guideword_id)
    if not guideword:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guideword not found")
    return svc._guideword_to_response(guideword)


@router.patch("/guidewords/{guideword_id}", response_model=GuidewordResponse)
async def update_guideword(
    guideword_id: str,
    update_data:  GuidewordUpdate,
    updated_by:   str                  = Query(default="system"),
    db:           AsyncIOMotorDatabase = Depends(get_db),
):
    svc       = HazopDataService(db)
    guideword = await svc.guideword_repo.get_by_id(guideword_id)
    result    = await svc.update_guideword(guideword_id, update_data)

    await _clear_embedding_cache(
        db, "guideword",
        guideword.guideword_id if guideword else None,
        update_data.guideword_id if update_data.guideword_id != (guideword.guideword_id if guideword else None) else None,
    )

    if guideword:
        await trigger_hazop_update_webhook(
            project_id=guideword.project_id, user_email=updated_by,
            update_type="data_setup", hazop_id=guideword.hazop_study_id,
        )
    return result


@router.delete("/guidewords/{guideword_id}")
async def delete_guideword(
    guideword_id: str,
    updated_by:   str                  = Query(default="system"),
    db:           AsyncIOMotorDatabase = Depends(get_db),
):
    svc       = HazopDataService(db)
    guideword = await svc.guideword_repo.get_by_id(guideword_id)

    deleted_count = 0
    if guideword:
        deleted_count = await _cascade_delete_mappings(
            db, guideword.hazop_study_id, "guideword_id", guideword_id
        )

    await _clear_embedding_cache(db, "guideword", guideword.guideword_id if guideword else None)
    result = await svc.delete_guideword(guideword_id)

    if guideword:
        await trigger_hazop_update_webhook(
            project_id=guideword.project_id, user_email=updated_by,
            update_type="data_setup", hazop_id=guideword.hazop_study_id,
        )
        if deleted_count > 0:
            await trigger_hazop_update_webhook(
                project_id=guideword.project_id, user_email=updated_by,
                update_type="worksheet", hazop_id=guideword.hazop_study_id,
            )
    return result


# =============================================================================
# HAZARDS
# =============================================================================

@router.post("/hazards/manual", response_model=BulkUploadResponse)
async def create_hazards_manual(
    data: HazardsManualRequest,
    db:   AsyncIOMotorDatabase = Depends(get_db),
):
    validated  = ManualProcessor().process_manual_data(
        [h.model_dump() for h in data.hazards], "hazards", data.hazop_study_id
    )
    result     = await HazopDataService(db).create_hazards_bulk(
        validated, "manual", data.uploaded_by, data.project_id, data.hazop_study_id
    )
    user_email = await _get_user_email(data.uploaded_by, db)
    await trigger_hazop_update_webhook(
        project_id=data.project_id, user_email=user_email,
        update_type="data_setup", hazop_id=data.hazop_study_id,
        metadata={"changeType": "hazard_add"},
    )
    return result


@router.post("/hazards/excel", response_model=BulkUploadResponse)
async def create_hazards_excel(
    project_id:     str                  = Form(...),
    hazop_study_id: str                  = Form(...),
    uploaded_by:    str                  = Form(...),
    file:           UploadFile           = File(...),
    db:             AsyncIOMotorDatabase = Depends(get_db),
):
    validated  = await _process_excel(file, "hazards", hazop_study_id)
    result     = await HazopDataService(db).create_hazards_bulk(
        validated, "excel", uploaded_by, project_id, hazop_study_id
    )
    user_email = await _get_user_email(uploaded_by, db)
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=user_email,
        update_type="data_setup", hazop_id=hazop_study_id,
        metadata={"changeType": "hazard_add"},
    )
    return result


@router.post("/hazards/image", response_model=BulkUploadResponse)
async def create_hazards_image(
    project_id:     str                  = Form(...),
    hazop_study_id: str                  = Form(...),
    uploaded_by:    str                  = Form(...),
    file:           UploadFile           = File(...),
    db:             AsyncIOMotorDatabase = Depends(get_db),
):
    validated  = await _process_image(file, "hazards", hazop_study_id)
    result     = await HazopDataService(db).create_hazards_bulk(
        validated, "image", uploaded_by, project_id, hazop_study_id
    )
    user_email = await _get_user_email(uploaded_by, db)
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=user_email,
        update_type="data_setup", hazop_id=hazop_study_id,
        metadata={"changeType": "hazard_add"},
    )
    return result


@router.get("/hazards/study/{hazop_study_id}", response_model=List[HazardResponse])
async def get_hazards_by_study(hazop_study_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    return await HazopDataService(db).get_hazards_by_study(hazop_study_id)


@router.get("/hazards/{hazard_id}", response_model=HazardResponse)
async def get_hazard(hazard_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    svc    = HazopDataService(db)
    hazard = await svc.hazard_repo.get_by_id(hazard_id)
    if not hazard:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hazard not found")
    return svc._hazard_to_response(hazard)


@router.patch("/hazards/{hazard_id}", response_model=HazardResponse)
async def update_hazard(
    hazard_id:   str,
    update_data: HazardUpdate,
    updated_by:  str                  = Query(default="system"),
    db:          AsyncIOMotorDatabase = Depends(get_db),
):
    svc    = HazopDataService(db)
    hazard = await svc.hazard_repo.get_by_id(hazard_id)
    if not hazard:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hazard not found")

    old_hazard_id    = hazard.hazard_id
    is_id_changing   = update_data.hazard_id is not None and update_data.hazard_id != old_hazard_id
    is_name_changing = update_data.name is not None and update_data.name != hazard.name

    result = await svc.update_hazard(hazard_id, update_data)
    await _clear_embedding_cache(
        db, "hazard", old_hazard_id,
        update_data.hazard_id if is_id_changing else None,
    )

    affected_combos = []
    if is_name_changing:
        from app.repos.hazard_mapping_repo import HazardMappingRepository
        mapping_repo = HazardMappingRepository(db)
        all_mappings = await mapping_repo.get_by_study_id(hazard.hazop_study_id)

        for mapping in all_mappings:
            if old_hazard_id not in mapping.hazard_ids:
                continue
            override_type = (
                mapping.hazard_metadata[old_hazard_id].override_type
                if mapping.hazard_metadata and old_hazard_id in mapping.hazard_metadata
                else None
            )
            if override_type == "manual":
                continue
            affected_combos.append({
                "functionId":  str(mapping.function_id),
                "guidewordId": str(mapping.guideword_id),
            })

    await trigger_hazop_update_webhook(
        project_id=hazard.project_id, user_email=updated_by,
        update_type="data_setup", hazop_id=hazard.hazop_study_id,
        metadata={
            "changeType":       "hazard_edit" if is_name_changing else "hazard_update",
            "affectedCombos":   affected_combos,
            "affectedMappings": [],
            "emptyMappings":    [],
            "hazardId":         result.hazard_id,
        },
    )

    if is_id_changing:
        await trigger_hazop_update_webhook(
            project_id=hazard.project_id, user_email=updated_by,
            update_type="data_setup", hazop_id=hazard.hazop_study_id,
            metadata={
                "changeType":  "hazard_id_rename",
                "oldHazardId": old_hazard_id,
                "newHazardId": result.hazard_id,
            },
        )

    return result


@router.delete("/hazards/{hazard_id}")
async def delete_hazard(
    hazard_id:  str,
    updated_by: str                  = Query(default="system"),
    db:         AsyncIOMotorDatabase = Depends(get_db),
):
    """Delete a hazard and remove it from all mapping documents that reference it."""
    svc           = HazopDataService(db)
    hazard        = await svc.hazard_repo.get_by_id(hazard_id)
    old_hazard_id = hazard.hazard_id if hazard else None
    empty_mappings: List[str] = []
    had_affected  = False

    if hazard and old_hazard_id:
        from app.repos.hazard_mapping_repo import HazardMappingRepository
        from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository
        from app.models.hazard_mapping import HazardMappingUpdate

        mapping_repo = HazardMappingRepository(db)
        func_repo    = FunctionRepository(db)
        gw_repo      = GuidewordRepository(db)

        all_mappings = await mapping_repo.get_by_study_id(hazard.hazop_study_id)
        affected     = [m for m in all_mappings if old_hazard_id in m.hazard_ids]
        had_affected = bool(affected)

        for mapping in affected:
            remaining_ids  = [hid for hid in mapping.hazard_ids if hid != old_hazard_id]
            remaining_meta = {k: v for k, v in (mapping.hazard_metadata or {}).items() if k != old_hazard_id}

            await mapping_repo.update(
                str(mapping.id),
                HazardMappingUpdate(hazard_ids=remaining_ids, hazard_metadata=remaining_meta),
            )

            if not remaining_ids:
                func = await func_repo.get_by_id(mapping.function_id)
                gw   = await gw_repo.get_by_id(mapping.guideword_id)
                if func and gw:
                    empty_mappings.append(f"{func.function_id}×{gw.guideword_id}")

    result = await svc.delete_hazard(hazard_id)
    await _clear_embedding_cache(db, "hazard", old_hazard_id)

    if hazard:
        await trigger_hazop_update_webhook(
            project_id=hazard.project_id, user_email=updated_by,
            update_type="data_setup", hazop_id=hazard.hazop_study_id,
            metadata={
                "changeType":    "hazard_delete",
                "emptyMappings": empty_mappings,
                "hazardId":      old_hazard_id,
            },
        )
        if had_affected:
            await trigger_hazop_update_webhook(
                project_id=hazard.project_id, user_email=updated_by,
                update_type="worksheet", hazop_id=hazard.hazop_study_id,
            )
    return result


# =============================================================================
# INBUILT HAZARDS
# =============================================================================

# @router.get("/inbuilt-hazards")
# async def get_inbuilt_hazards():
#     current   = Path(__file__).resolve().parent
#     file_path = None

#     for _ in range(10):
#         candidate = current / "data" / "inbuilt_hazards.json"
#         if candidate.exists():
#             file_path = candidate
#             break
#         current = current.parent

#     if not file_path:
#         raise HTTPException(
#             status_code=status.HTTP_404_NOT_FOUND,
#             detail=f"inbuilt_hazards.json not found (searched from {Path(__file__).resolve()})",
#         )

#     try:
#         with open(file_path) as f:
#             hazards = json.load(f)
#         return {"hazards": hazards, "count": len(hazards)}
#     except Exception as e:
#         raise HTTPException(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
#             detail=f"Failed to load inbuilt hazards: {e}",
#         )
        
from datetime import datetime
 
 
# ── Admin email guard ─────────────────────────────────────────────────────────
 
def _get_admin_emails() -> list[str]:
    raw = settings.INBUILT_HAZARDS_ADMIN_EMAILS
    return [e.strip().lower() for e in raw.split(",") if e.strip()]
 
 
def _verify_admin(requested_by: str) -> None:
    """Raise 403 if the caller is not in INBUILT_HAZARDS_ADMIN_EMAILS."""
    admin_emails = _get_admin_emails()
    if not admin_emails:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="INBUILT_HAZARDS_ADMIN_EMAILS is not configured on this server",
        )
    if requested_by.lower() not in admin_emails:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorised to manage the inbuilt hazard library",
        )
 

 
 
# =============================================================================
# GET /inbuilt-hazards — all users
# =============================================================================
 
@router.get("/inbuilt-hazards")
async def get_inbuilt_hazards(
    standard: str                  = Query("iso26262", description="Hazard library: 'iso26262' (default) or 'iso12100'"),
    db:       AsyncIOMotorDatabase = Depends(get_db),
):
    """Return hazards from the inbuilt library for the given standard.

    'iso26262' (default) also matches the legacy 55 hazards seeded before the
    `standard` field existed, so no migration of existing docs is required.
    """
    if standard == "iso12100":
        filt: dict = {"standard": "iso12100"}
    else:
        filt = {"$or": [
            {"standard": "iso26262"},
            {"standard": {"$exists": False}},
            {"standard": None},
        ]}
    docs = await db["inbuilt_hazards"].find(
        filt, {"_id": 0, "hazard_id": 1, "name": 1, "description": 1}
    ).sort("hazard_id", 1).to_list(length=None)
    return {"hazards": docs, "count": len(docs), "standard": standard}
 
 
# =============================================================================
# POST /inbuilt-hazards — admin only
# =============================================================================
 
@router.post("/inbuilt-hazards", status_code=status.HTTP_201_CREATED)
async def add_inbuilt_hazard(
    data:         InbuiltHazardCreate,
    requested_by: str                  = Query(..., description="Email of the requesting user"),
    db:           AsyncIOMotorDatabase = Depends(get_db),
):
    """Add a new hazard to the inbuilt library."""
    _verify_admin(requested_by)
 
    col = db["inbuilt_hazards"]
 
    # Duplicate ID check
    if await col.find_one({"hazard_id": {"$regex": f"^{data.hazard_id}$", "$options": "i"}}):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Hazard ID '{data.hazard_id}' already exists in the library",
        )
 
    # Duplicate name check
    if await col.find_one({"name": {"$regex": f"^{re.escape(data.name)}$", "$options": "i"}}):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"A hazard named '{data.name}' already exists in the library",
        )
 
    now = datetime.utcnow()
    doc = {
        "hazard_id":   data.hazard_id.upper(),
        "name":        data.name.strip(),
        "description": data.description.strip(),
        "standard":    data.standard or "iso26262",
        "created_at":  now,
        "updated_at":  now,
    }
 
    await col.insert_one(doc)
    total = await col.count_documents({})
 
    return {
        "hazard": _serialize_inbuilt_hazard(doc),
        "count":  total,
    }
 
 
# =============================================================================
# PATCH /inbuilt-hazards/{hazard_id} — admin only
# =============================================================================
 
@router.patch("/inbuilt-hazards/{hazard_id}")
async def update_inbuilt_hazard(
    hazard_id:    str,
    data:         InbuiltHazardUpdate,
    requested_by: str                  = Query(..., description="Email of the requesting user"),
    db:           AsyncIOMotorDatabase = Depends(get_db),
):
    """Update name or description of an existing library hazard."""
    _verify_admin(requested_by)
 
    col = db["inbuilt_hazards"]
 
    existing = await col.find_one(
        {"hazard_id": {"$regex": f"^{hazard_id}$", "$options": "i"}}
    )
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Hazard '{hazard_id}' not found in library",
        )
 
    changes: dict = {"updated_at": datetime.utcnow()}
 
    if data.name is not None:
        # Duplicate name check — exclude self
        conflict = await col.find_one({
            "name":      {"$regex": f"^{re.escape(data.name)}$", "$options": "i"},
            "hazard_id": {"$ne": existing["hazard_id"]},
        })
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"A hazard named '{data.name}' already exists in the library",
            )
        changes["name"] = data.name.strip()
 
    if data.description is not None:
        changes["description"] = data.description.strip()
 
    await col.update_one({"_id": existing["_id"]}, {"$set": changes})
 
    updated = await col.find_one({"_id": existing["_id"]})
    return {"hazard": _serialize_inbuilt_hazard(updated)}
 
 
# =============================================================================
# DELETE /inbuilt-hazards/{hazard_id} — admin only
# =============================================================================
 
@router.delete("/inbuilt-hazards/{hazard_id}")
async def delete_inbuilt_hazard(
    hazard_id:    str,
    requested_by: str                  = Query(..., description="Email of the requesting user"),
    db:           AsyncIOMotorDatabase = Depends(get_db),
):
    """Permanently remove a hazard from the inbuilt library."""
    _verify_admin(requested_by)
 
    col    = db["inbuilt_hazards"]
    result = await col.delete_one(
        {"hazard_id": {"$regex": f"^{hazard_id}$", "$options": "i"}}
    )
 
    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Hazard '{hazard_id}' not found in library",
        )
 
    total = await col.count_documents({})
    return {"deleted": hazard_id, "count": total}
 