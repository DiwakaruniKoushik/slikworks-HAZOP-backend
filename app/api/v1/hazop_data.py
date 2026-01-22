from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List
import base64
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

router = APIRouter()

# ==================== FUNCTIONS ENDPOINTS ====================

@router.post("/functions/manual", response_model=BulkUploadResponse)
async def create_functions_manual(
    project_id: str,
    hazop_study_id: str,
    uploaded_by: str,
    functions: List[FunctionCreate],
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Create functions via manual entry"""
    processor = ManualProcessor()
    validated_functions = processor.process_manual_data(
        [f.model_dump() for f in functions],
        "functions",
        hazop_study_id
    )
    
    service = HazopDataService(db)
    result = await service.create_functions_bulk(validated_functions, "manual", uploaded_by)
    
    # Trigger webhook for real-time updates
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=uploaded_by,
        update_type="functions"
    )
    
    return result


@router.post("/functions/excel", response_model=BulkUploadResponse)
async def create_functions_excel(
    project_id: str = Form(...),
    hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Upload functions via Excel file
    
    Expected Excel format:
    | Function ID | Function Name        |
    |-------------|----------------------|
    | F001        | Control Temperature  |
    | F002        | Monitor Pressure     |
    """
    if not file.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must be an Excel file (.xlsx or .xls)"
        )
    
    file_content = await file.read()
    
    processor = ExcelProcessor()
    items = await processor.process_excel(file_content, "functions", hazop_study_id)
    validated_functions = processor.validate_excel_data(items, "functions")
    
    service = HazopDataService(db)
    result = await service.create_functions_bulk(validated_functions, "excel", uploaded_by)
    
    # Trigger webhook for real-time updates
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=uploaded_by,
        update_type="functions"
    )
    
    return result


@router.post("/functions/image", response_model=BulkUploadResponse)
async def create_functions_image(
    project_id: str = Form(...),
    hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Upload functions via image (OCR extraction)"""
    if not file.content_type.startswith('image/'):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must be an image"
        )
    
    file_content = await file.read()
    image_base64 = base64.b64encode(file_content).decode('utf-8')
    
    processor = ImageProcessor()
    items = await processor.process_image(
        image_base64,
        file.content_type,
        "functions",
        hazop_study_id
    )
    validated_functions = processor.validate_excel_data(items, "functions")
    
    service = HazopDataService(db)
    result = await service.create_functions_bulk(validated_functions, "image", uploaded_by)
    
    # Trigger webhook for real-time updates
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=uploaded_by,
        update_type="functions"
    )
    
    return result


@router.get("/functions/study/{hazop_study_id}", response_model=List[FunctionResponse])
async def get_functions_by_study(
    hazop_study_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get all functions for a study"""
    service = HazopDataService(db)
    return await service.get_functions_by_study(hazop_study_id)


@router.get("/functions/{function_id}", response_model=FunctionResponse)
async def get_function(
    function_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get a specific function"""
    service = HazopDataService(db)
    function = await service.function_repo.get_by_id(function_id)
    if not function:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")
    return service._function_to_response(function)


@router.patch("/functions/{function_id}", response_model=FunctionResponse)
async def update_function(
    function_id: str,
    update_data: FunctionUpdate,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Update a function"""
    service = HazopDataService(db)
    
    # Get function to find project_id before updating
    function = await service.function_repo.get_by_id(function_id)
    project_id = function.project_id if function else None
    
    result = await service.update_function(function_id, update_data)
    
    # Trigger webhook for real-time updates
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email="system",
            update_type="functions"
        )
    
    return result


@router.delete("/functions/{function_id}")
async def delete_function(
    function_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Delete a function"""
    service = HazopDataService(db)
    
    # Get function before deleting to find project_id
    function = await service.function_repo.get_by_id(function_id)
    project_id = function.project_id if function else None
    
    result = await service.delete_function(function_id)
    
    # Trigger webhook for real-time updates
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email="system",
            update_type="functions"
        )
    
    return result


# ==================== GUIDEWORDS ENDPOINTS ====================

@router.post("/guidewords/manual", response_model=BulkUploadResponse)
async def create_guidewords_manual(
    project_id: str,
    hazop_study_id: str,
    uploaded_by: str,
    guidewords: List[GuidewordCreate],
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Create guidewords via manual entry"""
    processor = ManualProcessor()
    validated_guidewords = processor.process_manual_data(
        [g.model_dump() for g in guidewords],
        "guidewords",
        hazop_study_id
    )
    
    service = HazopDataService(db)
    result = await service.create_guidewords_bulk(validated_guidewords, "manual", uploaded_by)
    
    # Trigger webhook for real-time updates
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=uploaded_by,
        update_type="guidewords"
    )
    
    return result


@router.post("/guidewords/excel", response_model=BulkUploadResponse)
async def create_guidewords_excel(
    project_id: str = Form(...),
    hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Upload guidewords via Excel file
    
    Expected Excel format:
    | Guideword ID | Guideword Name |
    |--------------|----------------|
    | GW001        | No             |
    | GW002        | More           |
    """
    if not file.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must be an Excel file (.xlsx or .xls)"
        )
    
    file_content = await file.read()
    
    processor = ExcelProcessor()
    items = await processor.process_excel(file_content, "guidewords", hazop_study_id)
    validated_guidewords = processor.validate_excel_data(items, "guidewords")
    
    service = HazopDataService(db)
    result = await service.create_guidewords_bulk(validated_guidewords, "excel", uploaded_by)
    
    # Trigger webhook for real-time updates
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=uploaded_by,
        update_type="guidewords"
    )
    
    return result


@router.post("/guidewords/image", response_model=BulkUploadResponse)
async def create_guidewords_image(
    project_id: str = Form(...),
    hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Upload guidewords via image (OCR extraction)"""
    if not file.content_type.startswith('image/'):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must be an image"
        )
    
    file_content = await file.read()
    image_base64 = base64.b64encode(file_content).decode('utf-8')
    
    processor = ImageProcessor()
    items = await processor.process_image(
        image_base64,
        file.content_type,
        "guidewords",
        hazop_study_id
    )
    validated_guidewords = processor.validate_excel_data(items, "guidewords")
    
    service = HazopDataService(db)
    result = await service.create_guidewords_bulk(validated_guidewords, "image", uploaded_by)
    
    # Trigger webhook for real-time updates
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=uploaded_by,
        update_type="guidewords"
    )
    
    return result


@router.get("/guidewords/study/{hazop_study_id}", response_model=List[GuidewordResponse])
async def get_guidewords_by_study(
    hazop_study_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get all guidewords for a study"""
    service = HazopDataService(db)
    return await service.get_guidewords_by_study(hazop_study_id)


@router.get("/guidewords/{guideword_id}", response_model=GuidewordResponse)
async def get_guideword(
    guideword_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get a specific guideword"""
    service = HazopDataService(db)
    guideword = await service.guideword_repo.get_by_id(guideword_id)
    if not guideword:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guideword not found")
    return service._guideword_to_response(guideword)


@router.patch("/guidewords/{guideword_id}", response_model=GuidewordResponse)
async def update_guideword(
    guideword_id: str,
    update_data: GuidewordUpdate,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Update a guideword"""
    service = HazopDataService(db)
    
    # Get guideword to find project_id before updating
    guideword = await service.guideword_repo.get_by_id(guideword_id)
    project_id = guideword.project_id if guideword else None
    
    result = await service.update_guideword(guideword_id, update_data)
    
    # Trigger webhook for real-time updates
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email="system",
            update_type="guidewords"
        )
    
    return result


@router.delete("/guidewords/{guideword_id}")
async def delete_guideword(
    guideword_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Delete a guideword"""
    service = HazopDataService(db)
    
    # Get guideword before deleting to find project_id
    guideword = await service.guideword_repo.get_by_id(guideword_id)
    project_id = guideword.project_id if guideword else None
    
    result = await service.delete_guideword(guideword_id)
    
    # Trigger webhook for real-time updates
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email="system",
            update_type="guidewords"
        )
    
    return result


# ==================== HAZARDS ENDPOINTS ====================

@router.post("/hazards/manual", response_model=BulkUploadResponse)
async def create_hazards_manual(
    project_id: str,
    hazop_study_id: str,
    uploaded_by: str,
    hazards: List[HazardCreate],
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Create hazards via manual entry"""
    processor = ManualProcessor()
    validated_hazards = processor.process_manual_data(
        [h.model_dump() for h in hazards],
        "hazards",
        hazop_study_id
    )
    
    service = HazopDataService(db)
    result = await service.create_hazards_bulk(validated_hazards, "manual", uploaded_by)
    
    # Trigger webhook for real-time updates
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=uploaded_by,
        update_type="hazards"
    )
    
    return result


@router.post("/hazards/excel", response_model=BulkUploadResponse)
async def create_hazards_excel(
    project_id: str = Form(...),
    hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Upload hazards via Excel file
    
    Expected Excel format:
    | Hazard ID | Hazard Name |
    |-----------|-------------|
    | H001      | Fire        |
    | H002      | Explosion   |
    """
    if not file.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must be an Excel file (.xlsx or .xls)"
        )
    
    file_content = await file.read()
    
    processor = ExcelProcessor()
    items = await processor.process_excel(file_content, "hazards", hazop_study_id)
    validated_hazards = processor.validate_excel_data(items, "hazards")
    
    service = HazopDataService(db)
    result = await service.create_hazards_bulk(validated_hazards, "excel", uploaded_by)
    
    # Trigger webhook for real-time updates
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=uploaded_by,
        update_type="hazards"
    )
    
    return result


@router.post("/hazards/image", response_model=BulkUploadResponse)
async def create_hazards_image(
    project_id: str = Form(...),
    hazop_study_id: str = Form(...),
    uploaded_by: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Upload hazards via image (OCR extraction)"""
    if not file.content_type.startswith('image/'):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must be an image"
        )
    
    file_content = await file.read()
    image_base64 = base64.b64encode(file_content).decode('utf-8')
    
    processor = ImageProcessor()
    items = await processor.process_image(
        image_base64,
        file.content_type,
        "hazards",
        hazop_study_id
    )
    validated_hazards = processor.validate_excel_data(items, "hazards")
    
    service = HazopDataService(db)
    result = await service.create_hazards_bulk(validated_hazards, "image", uploaded_by)
    
    # Trigger webhook for real-time updates
    await trigger_hazop_update_webhook(
        project_id=project_id,
        user_email=uploaded_by,
        update_type="hazards"
    )
    
    return result


@router.get("/hazards/study/{hazop_study_id}", response_model=List[HazardResponse])
async def get_hazards_by_study(
    hazop_study_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get all hazards for a study"""
    service = HazopDataService(db)
    return await service.get_hazards_by_study(hazop_study_id)


@router.get("/hazards/{hazard_id}", response_model=HazardResponse)
async def get_hazard(
    hazard_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Get a specific hazard"""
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
    """Update a hazard"""
    service = HazopDataService(db)
    
    # Get hazard to find project_id before updating
    hazard = await service.hazard_repo.get_by_id(hazard_id)
    project_id = hazard.project_id if hazard else None
    
    result = await service.update_hazard(hazard_id, update_data)
    
    # Trigger webhook for real-time updates
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email="system",
            update_type="hazards"
        )
    
    return result


@router.delete("/hazards/{hazard_id}")
async def delete_hazard(
    hazard_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db)
):
    """Delete a hazard"""
    service = HazopDataService(db)
    
    # Get hazard before deleting to find project_id
    hazard = await service.hazard_repo.get_by_id(hazard_id)
    project_id = hazard.project_id if hazard else None
    
    result = await service.delete_hazard(hazard_id)
    
    # Trigger webhook for real-time updates
    if project_id:
        await trigger_hazop_update_webhook(
            project_id=project_id,
            user_email="system",
            update_type="hazards"
        )
    
    return result