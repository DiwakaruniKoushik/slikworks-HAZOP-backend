# app/api/v1/hazop_data.py

"""
HAZOP Data Management Endpoints
Handles Functions, Guidewords, and Hazards with multiple upload methods
"""

from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List
import base64
import asyncio
import json
from pydantic import BaseModel, ConfigDict, Field
from pathlib import Path
from app.deps import get_db
from app.services.hazop_data_service import HazopDataService
from app.services.upload_processors import ExcelProcessor, ImageProcessor, ManualProcessor
from app.models.hazop_data import (
    FunctionCreate, FunctionResponse, FunctionUpdate,
    GuidewordCreate, GuidewordResponse, GuidewordUpdate,
    HazardCreate, HazardResponse, HazardUpdate,
    BulkUploadResponse
)
from app.utils.webhook_helper import trigger_hazop_update_webhook
from app.services.semantic_matching_singleton import get_semantic_service

router = APIRouter()

# ============================================================================
# REQUEST MODELS FOR MANUAL ENTRY
# ============================================================================

class FunctionsManualRequest(BaseModel):
    project_id: str = Field(alias="projectId")
    hazop_study_id: str = Field(alias="hazopStudyId")
    uploaded_by: str = Field(alias="uploadedBy")
    functions: List[FunctionCreate]
    model_config = ConfigDict(populate_by_name=True)

class GuidewordsManualRequest(BaseModel):
    project_id: str = Field(alias="projectId")
    hazop_study_id: str = Field(alias="hazopStudyId")
    uploaded_by: str = Field(alias="uploadedBy")
    guidewords: List[GuidewordCreate]
    model_config = ConfigDict(populate_by_name=True)

class HazardsManualRequest(BaseModel):
    project_id: str = Field(alias="projectId")
    hazop_study_id: str = Field(alias="hazopStudyId")
    uploaded_by: str = Field(alias="uploadedBy")
    hazards: List[HazardCreate]
    model_config = ConfigDict(populate_by_name=True)

# ============================================================================
# FUNCTIONS ENDPOINTS
# ============================================================================

@router.post("/functions/manual", response_model=BulkUploadResponse)
async def create_functions_manual(
    data: FunctionsManualRequest,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    processor = ManualProcessor()
    validated_functions = processor.process_manual_data(
        [f.model_dump() for f in data.functions], "functions", data.hazop_study_id
    )
    service = HazopDataService(db)
    result = await service.create_functions_bulk(
        validated_functions, "manual", data.uploaded_by, data.project_id, data.hazop_study_id
    )
    # ✅ Pass created MongoDB IDs so frontend can auto-generate mappings per function
    created_ids = [item["id"] for item in result.items if "id" in item]
    print(f"✅ Created functions (manual): {created_ids}")
    await trigger_hazop_update_webhook(
        project_id=data.project_id, user_email=data.uploaded_by,
        update_type="data_setup", hazop_id=data.hazop_study_id,
        metadata={
            "changeType": "function_add",
            "functionIds": created_ids,
        }
    )
    return result


@router.post("/functions/excel", response_model=BulkUploadResponse)
async def create_functions_excel(
    project_id: str = Form(...), hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...), file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    if not file.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File must be an Excel file")
    file_content = await file.read()
    processor = ExcelProcessor()
    items = await processor.process_excel(file_content, "functions", hazop_study_id)
    validated_functions = processor.validate_excel_data(items, "functions")
    service = HazopDataService(db)
    result = await service.create_functions_bulk(
        validated_functions, "excel", uploaded_by, project_id, hazop_study_id
    )
    created_ids = [item["id"] for item in result.items if "id" in item]
    print(f"✅ Created functions (excel): {created_ids}")
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=uploaded_by,
        update_type="data_setup", hazop_id=hazop_study_id,
        metadata={
            "changeType": "function_add",
            "functionIds": created_ids,
        }
    )
    return result


@router.post("/functions/image", response_model=BulkUploadResponse)
async def create_functions_image(
    project_id: str = Form(...), hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...), file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    if not file.content_type.startswith('image/'):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File must be an image")
    file_content = await file.read()
    image_base64 = base64.b64encode(file_content).decode('utf-8')
    image_processor = ImageProcessor()
    items = await image_processor.process_image(image_base64, file.content_type, "functions", hazop_study_id)
    excel_processor = ExcelProcessor()
    validated_functions = excel_processor.validate_excel_data(items, "functions")
    service = HazopDataService(db)
    result = await service.create_functions_bulk(
        validated_functions, "image", uploaded_by, project_id, hazop_study_id
    )
    created_ids = [item["id"] for item in result.items if "id" in item]
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=uploaded_by,
        update_type="data_setup", hazop_id=hazop_study_id,
        metadata={
            "changeType": "function_add",
            "functionIds": created_ids,
        }
    )
    return result


@router.get("/functions/study/{hazop_study_id}", response_model=List[FunctionResponse])
async def get_functions_by_study(hazop_study_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    service = HazopDataService(db)
    return await service.get_functions_by_study(hazop_study_id)


@router.get("/functions/{function_id}", response_model=FunctionResponse)
async def get_function(function_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    service = HazopDataService(db)
    function = await service.function_repo.get_by_id(function_id)
    if not function:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")
    return service._function_to_response(function)


@router.patch("/functions/{function_id}", response_model=FunctionResponse)
async def update_function(
    function_id: str, update_data: FunctionUpdate,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    service = HazopDataService(db)
    function = await service.function_repo.get_by_id(function_id)
    project_id = function.project_id if function else None
    hazop_study_id = function.hazop_study_id if function else None
    old_function_id = function.function_id if function else None
    result = await service.update_function(function_id, update_data)
    try:
        semantic_service = await get_semantic_service(db)
        if old_function_id:
            semantic_service.clear_cache_for_entity("function", old_function_id)
        if update_data.function_id and update_data.function_id != old_function_id:
            semantic_service.clear_cache_for_entity("function", update_data.function_id)
    except Exception as e:
        print(f"⚠️ Failed to clear embedding cache: {e}")
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id, user_email="system",
            update_type="data_setup", hazop_id=hazop_study_id,
            metadata={
                "changeType": "function_edit",
                "functionId": function_id,  # ✅ MongoDB _id — matches frontend expectation
            }
        )
    return result


@router.delete("/functions/{function_id}")
async def delete_function(function_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    service = HazopDataService(db)
    function = await service.function_repo.get_by_id(function_id)
    project_id = function.project_id if function else None
    hazop_study_id = function.hazop_study_id if function else None

    # Cascade-delete all mappings for this function before deleting the function itself
    deleted_mapping_count = 0
    if function and hazop_study_id:
        from app.repos.hazard_mapping_repo import HazardMappingRepository
       

        mapping_repo = HazardMappingRepository(db)
        all_mappings = await mapping_repo.get_by_study_id(hazop_study_id)

        # ✅ Mappings store the MongoDB _id of the function (not the label like "F001")
        function_mappings = [m for m in all_mappings if m.function_id == function_id]

        if function_mappings:
            delete_results = await asyncio.gather(*[
                mapping_repo.delete_by_function_guideword(
                    hazop_study_id, m.function_id, m.guideword_id
                )
                for m in function_mappings
            ], return_exceptions=True)
            deleted_mapping_count = sum(1 for r in delete_results if r is True)
            print(f"🗑️ Deleted {deleted_mapping_count} mappings for function {function_id}")

    result = await service.delete_function(function_id)

    if function:
        try:
            semantic_service = await get_semantic_service(db)
            semantic_service.clear_cache_for_entity("function", function.function_id)
        except Exception as e:
            print(f"⚠️ Failed to clear embedding cache: {e}")

    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id, user_email="system",
            update_type="data_setup", hazop_id=hazop_study_id
        )
        if deleted_mapping_count > 0:
            await trigger_hazop_update_webhook(
                project_id=project_id, user_email="system",
                update_type="worksheet", hazop_id=hazop_study_id
            )

    return result



# ============================================================================
# GUIDEWORDS ENDPOINTS
# ============================================================================

@router.post("/guidewords/manual", response_model=BulkUploadResponse)
async def create_guidewords_manual(
    data: GuidewordsManualRequest, db: AsyncIOMotorDatabase = Depends(get_db)
):
    processor = ManualProcessor()
    validated_guidewords = processor.process_manual_data(
        [g.model_dump() for g in data.guidewords], "guidewords", data.hazop_study_id
    )
    service = HazopDataService(db)
    result = await service.create_guidewords_bulk(
        validated_guidewords, "manual", data.uploaded_by, data.project_id, data.hazop_study_id
    )
    await trigger_hazop_update_webhook(
        project_id=data.project_id, user_email=data.uploaded_by,
        update_type="data_setup", hazop_id=data.hazop_study_id
    )
    return result


@router.post("/guidewords/excel", response_model=BulkUploadResponse)
async def create_guidewords_excel(
    project_id: str = Form(...), hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...), file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    if not file.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File must be an Excel file")
    file_content = await file.read()
    processor = ExcelProcessor()
    items = await processor.process_excel(file_content, "guidewords", hazop_study_id)
    validated_guidewords = processor.validate_excel_data(items, "guidewords")
    service = HazopDataService(db)
    result = await service.create_guidewords_bulk(
        validated_guidewords, "excel", uploaded_by, project_id, hazop_study_id
    )
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=uploaded_by,
        update_type="data_setup", hazop_id=hazop_study_id
    )
    return result


@router.post("/guidewords/image", response_model=BulkUploadResponse)
async def create_guidewords_image(
    project_id: str = Form(...), hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...), file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    if not file.content_type.startswith('image/'):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File must be an image")
    file_content = await file.read()
    image_base64 = base64.b64encode(file_content).decode('utf-8')
    image_processor = ImageProcessor()
    items = await image_processor.process_image(image_base64, file.content_type, "guidewords", hazop_study_id)
    excel_processor = ExcelProcessor()
    validated_guidewords = excel_processor.validate_excel_data(items, "guidewords")
    service = HazopDataService(db)
    result = await service.create_guidewords_bulk(
        validated_guidewords, "image", uploaded_by, project_id, hazop_study_id
    )
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=uploaded_by,
        update_type="data_setup", hazop_id=hazop_study_id
    )
    return result


@router.get("/guidewords/study/{hazop_study_id}", response_model=List[GuidewordResponse])
async def get_guidewords_by_study(hazop_study_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    service = HazopDataService(db)
    return await service.get_guidewords_by_study(hazop_study_id)


@router.get("/guidewords/{guideword_id}", response_model=GuidewordResponse)
async def get_guideword(guideword_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    service = HazopDataService(db)
    guideword = await service.guideword_repo.get_by_id(guideword_id)
    if not guideword:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guideword not found")
    return service._guideword_to_response(guideword)


@router.patch("/guidewords/{guideword_id}", response_model=GuidewordResponse)
async def update_guideword(
    guideword_id: str, update_data: GuidewordUpdate,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    service = HazopDataService(db)
    guideword = await service.guideword_repo.get_by_id(guideword_id)
    project_id = guideword.project_id if guideword else None
    hazop_study_id = guideword.hazop_study_id if guideword else None
    old_guideword_id = guideword.guideword_id if guideword else None
    result = await service.update_guideword(guideword_id, update_data)
    try:
        semantic_service = await get_semantic_service(db)
        if old_guideword_id:
            semantic_service.clear_cache_for_entity("guideword", old_guideword_id)
        if update_data.guideword_id and update_data.guideword_id != old_guideword_id:
            semantic_service.clear_cache_for_entity("guideword", update_data.guideword_id)
    except Exception as e:
        print(f"⚠️ Failed to clear embedding cache: {e}")
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id, user_email="system",
            update_type="data_setup", hazop_id=hazop_study_id
        )
    return result


@router.delete("/guidewords/{guideword_id}")
async def delete_guideword(guideword_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    service = HazopDataService(db)
    guideword = await service.guideword_repo.get_by_id(guideword_id)
    project_id = guideword.project_id if guideword else None
    hazop_study_id = guideword.hazop_study_id if guideword else None

    # Cascade-delete all mappings for this guideword (same fix as delete_function)
    deleted_mapping_count = 0
    if guideword and hazop_study_id:
        from app.repos.hazard_mapping_repo import HazardMappingRepository

        mapping_repo = HazardMappingRepository(db)
        all_mappings = await mapping_repo.get_by_study_id(hazop_study_id)

        # ✅ Mappings store the MongoDB _id of the guideword (not the label like "GW1")
        guideword_mappings = [m for m in all_mappings if m.guideword_id == guideword_id]

        if guideword_mappings:
            delete_results = await asyncio.gather(*[
                mapping_repo.delete_by_function_guideword(
                    hazop_study_id, m.function_id, m.guideword_id
                )
                for m in guideword_mappings
            ], return_exceptions=True)
            deleted_mapping_count = sum(1 for r in delete_results if r is True)
            print(f"🗑️ Deleted {deleted_mapping_count} mappings for guideword {guideword_id}")

    if guideword:
        try:
            semantic_service = await get_semantic_service(db)
            semantic_service.clear_cache_for_entity("guideword", guideword.guideword_id)
        except Exception as e:
            print(f"⚠️ Failed to clear embedding cache: {e}")

    result = await service.delete_guideword(guideword_id)

    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id, user_email="system",
            update_type="data_setup", hazop_id=hazop_study_id
        )
        if deleted_mapping_count > 0:
            await trigger_hazop_update_webhook(
                project_id=project_id, user_email="system",
                update_type="worksheet", hazop_id=hazop_study_id
            )

    return result


# ============================================================================
# HAZARDS ENDPOINTS
# ============================================================================

@router.post("/hazards/manual", response_model=BulkUploadResponse)
async def create_hazards_manual(
    data: HazardsManualRequest, db: AsyncIOMotorDatabase = Depends(get_db)
):
    processor = ManualProcessor()
    validated_hazards = processor.process_manual_data(
        [h.model_dump() for h in data.hazards], "hazards", data.hazop_study_id
    )
    service = HazopDataService(db)
    result = await service.create_hazards_bulk(
        validated_hazards, "manual", data.uploaded_by, data.project_id, data.hazop_study_id
    )
    await trigger_hazop_update_webhook(
        project_id=data.project_id, user_email=data.uploaded_by,
        update_type="data_setup", hazop_id=data.hazop_study_id,
        metadata={"changeType": "hazard_add"}
    )
    return result


@router.post("/hazards/excel", response_model=BulkUploadResponse)
async def create_hazards_excel(
    project_id: str = Form(...), hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...), file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    if not file.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File must be an Excel file")
    file_content = await file.read()
    processor = ExcelProcessor()
    items = await processor.process_excel(file_content, "hazards", hazop_study_id)
    validated_hazards = processor.validate_excel_data(items, "hazards")
    service = HazopDataService(db)
    result = await service.create_hazards_bulk(
        validated_hazards, "excel", uploaded_by, project_id, hazop_study_id
    )
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=uploaded_by,
        update_type="data_setup", hazop_id=hazop_study_id,
        metadata={"changeType": "hazard_add"}
    )
    return result


@router.post("/hazards/image", response_model=BulkUploadResponse)
async def create_hazards_image(
    project_id: str = Form(...), hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...), file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    if not file.content_type.startswith('image/'):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File must be an image")
    file_content = await file.read()
    image_base64 = base64.b64encode(file_content).decode('utf-8')
    image_processor = ImageProcessor()
    items = await image_processor.process_image(image_base64, file.content_type, "hazards", hazop_study_id)
    excel_processor = ExcelProcessor()
    validated_hazards = excel_processor.validate_excel_data(items, "hazards")
    service = HazopDataService(db)
    result = await service.create_hazards_bulk(
        validated_hazards, "image", uploaded_by, project_id, hazop_study_id
    )
    await trigger_hazop_update_webhook(
        project_id=project_id, user_email=uploaded_by,
        update_type="data_setup", hazop_id=hazop_study_id,
        metadata={"changeType": "hazard_add"}
    )
    return result


@router.get("/hazards/study/{hazop_study_id}", response_model=List[HazardResponse])
async def get_hazards_by_study(hazop_study_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    service = HazopDataService(db)
    return await service.get_hazards_by_study(hazop_study_id)


@router.get("/hazards/{hazard_id}", response_model=HazardResponse)
async def get_hazard(hazard_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    service = HazopDataService(db)
    hazard = await service.hazard_repo.get_by_id(hazard_id)
    if not hazard:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hazard not found")
    return service._hazard_to_response(hazard)


@router.patch("/hazards/{hazard_id}", response_model=HazardResponse)
async def update_hazard(
    hazard_id: str,
    update_data: HazardUpdate,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Update a hazard — fires webhook so frontend can offer regeneration"""
    service = HazopDataService(db)

    hazard = await service.hazard_repo.get_by_id(hazard_id)
    if not hazard:
        raise HTTPException(status_code=404, detail="Hazard not found")

    project_id = hazard.project_id
    hazop_study_id = hazard.hazop_study_id
    old_hazard_id = hazard.hazard_id
    is_hazard_id_changing = (
        update_data.hazard_id is not None and
        update_data.hazard_id != hazard.hazard_id
    )
    is_name_changing = (
        update_data.name is not None and
        update_data.name != hazard.name
    )
    print(f"🔍 old name: '{hazard.name}', new name: '{update_data.name}', is_name_changing: {is_name_changing}")

    result = await service.update_hazard(hazard_id, update_data)

    # Clear cached embedding
    try:
        semantic_service = await get_semantic_service(db)
        if old_hazard_id:
            semantic_service.clear_cache_for_entity("hazard", old_hazard_id)
        if update_data.hazard_id and update_data.hazard_id != old_hazard_id:
            semantic_service.clear_cache_for_entity("hazard", update_data.hazard_id)
    except Exception as e:
        print(f"⚠️ Failed to clear embedding cache: {e}")

    # Find which combos contain this hazard — frontend decides whether to regenerate
    affected_combos = []

    if is_name_changing:
        from app.repos.hazard_mapping_repo import HazardMappingRepository
        from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository

        mapping_repo = HazardMappingRepository(db)
        func_repo = FunctionRepository(db)
        gw_repo = GuidewordRepository(db)

        all_mappings = await mapping_repo.get_by_study_id(hazop_study_id)
        print(f"📋 Total mappings in study: {len(all_mappings)}")
        print(f"📋 Mappings containing {old_hazard_id}: {[str(m.id) for m in all_mappings if old_hazard_id in m.hazard_ids]}")
        print(f"🔍 Looking for old_hazard_id: '{old_hazard_id}' (type: {type(old_hazard_id)})")

        for mapping in all_mappings:
            if old_hazard_id not in mapping.hazard_ids:
                continue
            print(f"🔁 Processing mapping {mapping.id}, hazard_ids: {mapping.hazard_ids}")

            try:
                print(f"🔍 Found mapping with {old_hazard_id}: func={mapping.function_id}, gw={mapping.guideword_id}")
                print(f"   hazard_metadata keys: {list(mapping.hazard_metadata.keys()) if mapping.hazard_metadata else 'None'}")
                print(f"   override_type for {old_hazard_id}: {mapping.hazard_metadata.get(old_hazard_id, {}).override_type if mapping.hazard_metadata and old_hazard_id in mapping.hazard_metadata else 'NOT IN METADATA'}")

                # Only flag semantic mappings — skip manually mapped hazards
                override_type = None
                if mapping.hazard_metadata and old_hazard_id in mapping.hazard_metadata:
                    override_type = mapping.hazard_metadata[old_hazard_id].override_type

                if override_type == "manual":
                    print(f"   🛡️ Skipping manual mapping for {old_hazard_id}")
                    continue

                affected_combos.append({
                    "functionId": str(mapping.function_id),
                    "guidewordId": str(mapping.guideword_id)
                })
            except Exception as e:
                import traceback
                print(f"❌ Loop error for mapping {mapping.id}: {e}")
                traceback.print_exc()

    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email="system",
            update_type="data_setup",
            hazop_id=hazop_study_id,
            metadata={
                "changeType": "hazard_edit" if is_name_changing else "hazard_update",
                "affectedCombos": affected_combos,
                "affectedMappings": [],
                "emptyMappings": [],
                "hazardId": result.hazard_id
            }
        )
        if is_hazard_id_changing:
            await trigger_hazop_update_webhook(
                project_id=project_id,
                user_email="system",
                update_type="worksheet",
                hazop_id=hazop_study_id
            )

    return result


@router.delete("/hazards/{hazard_id}")
async def delete_hazard(
    hazard_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Delete a hazard and clean up all mappings that reference it"""
    service = HazopDataService(db)

    hazard = await service.hazard_repo.get_by_id(hazard_id)
    project_id = hazard.project_id if hazard else None
    hazop_study_id = hazard.hazop_study_id if hazard else None
    old_hazard_id = hazard.hazard_id if hazard else None

    # Find affected mappings BEFORE deleting
    empty_mappings = []
    had_affected = False

    if hazard and old_hazard_id:
        from app.repos.hazard_mapping_repo import HazardMappingRepository
        from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository
        from app.models.hazard_mapping import HazardMappingUpdate

        mapping_repo = HazardMappingRepository(db)
        func_repo = FunctionRepository(db)
        gw_repo = GuidewordRepository(db)

        all_mappings = await mapping_repo.get_by_study_id(hazop_study_id)
        affected = [m for m in all_mappings if old_hazard_id in m.hazard_ids]
        had_affected = len(affected) > 0

        for mapping in affected:
            updated_hazard_ids = [hid for hid in mapping.hazard_ids if hid != old_hazard_id]
            updated_metadata = {
                k: v for k, v in (mapping.hazard_metadata or {}).items()
                if k != old_hazard_id
            }

            await mapping_repo.update(
                str(mapping.id),
                HazardMappingUpdate(
                    hazard_ids=updated_hazard_ids,
                    hazard_metadata=updated_metadata
                )
            )

            if len(updated_hazard_ids) == 0:
                func = await func_repo.get_by_id(mapping.function_id)
                gw = await gw_repo.get_by_id(mapping.guideword_id)
                if func and gw:
                    empty_mappings.append(f"{func.function_id}×{gw.guideword_id}")

    result = await service.delete_hazard(hazard_id)

    if hazard:
        try:
            semantic_service = await get_semantic_service(db)
            semantic_service.clear_cache_for_entity("hazard", old_hazard_id)
        except Exception as e:
            print(f"⚠️ Failed to clear embedding cache: {e}")

    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email="system",
            update_type="data_setup",
            hazop_id=hazop_study_id,
            metadata={
                "changeType": "hazard_delete",
                "emptyMappings": empty_mappings,
                "hazardId": old_hazard_id
            }
        )
        if had_affected:
            await trigger_hazop_update_webhook(
                project_id=project_id,
                user_email="system",
                update_type="worksheet",
                hazop_id=hazop_study_id
            )

    return result


# ============================================================================
# INBUILT HAZARDS ENDPOINT — append to bottom of hazop_data.py
# ============================================================================

@router.get("/inbuilt-hazards")
async def get_inbuilt_hazards():
    # Walk up from this file until we find the 'data' directory.
    # This works on both localhost and Railway regardless of how deep
    # the project is nested in the filesystem.
    current = Path(__file__).resolve().parent
    file_path = None

    for _ in range(10):  # max 10 levels up — safety limit
        candidate = current / "data" / "inbuilt_hazards.json"
        if candidate.exists():
            file_path = candidate
            break
        current = current.parent

    if not file_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"inbuilt_hazards.json not found in any parent directory of {Path(__file__).resolve()}"
        )

    try:
        with open(file_path, "r") as f:
            hazards = json.load(f)
        return {"hazards": hazards, "count": len(hazards)}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to load inbuilt hazards: {str(e)}"
        )