# app/services/hazop_data_service.py

"""
HAZOP Data Service Layer
Business logic for Functions, Guidewords, and Hazards
"""

from app.utils.webhook_helper import trigger_hazop_update_webhook
from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List
from fastapi import HTTPException, status
from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository, HazardRepository
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.models.hazop_data import (
    FunctionCreate, FunctionUpdate, FunctionResponse,
    GuidewordCreate, GuidewordUpdate, GuidewordResponse,
    HazardCreate, HazardUpdate, HazardResponse,
    BulkUploadResponse, FunctionInDB, HazardInDB, GuidewordInDB
)

class HazopDataService:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.function_repo = FunctionRepository(db)
        self.guideword_repo = GuidewordRepository(db)
        self.hazard_repo = HazardRepository(db)
        self.hazard_mapping_repo = HazardMappingRepository(db)

    # ==================== Function Methods ====================
    
    async def create_functions_bulk(
        self, 
        functions: List[FunctionCreate], 
        upload_method: str, 
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str
    ) -> BulkUploadResponse:
        """Create multiple functions at once"""
        created_functions = await self.function_repo.create_many(
            functions, 
            upload_method, 
            uploaded_by,
            project_id,
            hazop_study_id
        )
        
        return BulkUploadResponse(
            success=True,
            data_type="functions",
            count=len(created_functions),
            items=[self._function_to_response(f).model_dump() for f in created_functions],
            message=f"Successfully created {len(created_functions)} functions"
        )

    async def get_functions_by_study(self, hazop_study_id: str) -> List[FunctionResponse]:
        """Get all functions for a study"""
        functions = await self.function_repo.get_by_study_id(hazop_study_id)
        return [self._function_to_response(f) for f in functions]

    async def update_function(self, function_id: str, update_data: FunctionUpdate) -> FunctionResponse:
        """Update a function"""
        function = await self.function_repo.update(function_id, update_data)
        if not function:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")
        return self._function_to_response(function)

    async def delete_function(self, function_id: str) -> dict:
        """Delete a function"""
        success = await self.function_repo.delete(function_id)
        if not success:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")
        return {"message": "Function deleted successfully"}

    # ==================== Guideword Methods ====================
    
    async def create_guidewords_bulk(
        self, 
        guidewords: List[GuidewordCreate], 
        upload_method: str, 
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str
    ) -> BulkUploadResponse:
        """Create multiple guidewords at once"""
        created_guidewords = await self.guideword_repo.create_many(
            guidewords, 
            upload_method, 
            uploaded_by,
            project_id,
            hazop_study_id
        )
        
        return BulkUploadResponse(
            success=True,
            data_type="guidewords",
            count=len(created_guidewords),
            items=[self._guideword_to_response(g).model_dump() for g in created_guidewords],
            message=f"Successfully created {len(created_guidewords)} guidewords"
        )

    async def get_guidewords_by_study(self, hazop_study_id: str) -> List[GuidewordResponse]:
        """Get all guidewords for a study"""
        guidewords = await self.guideword_repo.get_by_study_id(hazop_study_id)
        return [self._guideword_to_response(g) for g in guidewords]

    async def update_guideword(self, guideword_id: str, update_data: GuidewordUpdate) -> GuidewordResponse:
        """Update a guideword"""
        guideword = await self.guideword_repo.update(guideword_id, update_data)
        if not guideword:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guideword not found")
        return self._guideword_to_response(guideword)

    async def delete_guideword(self, guideword_id: str) -> dict:
        """Delete a guideword"""
        success = await self.guideword_repo.delete(guideword_id)
        if not success:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guideword not found")
        return {"message": "Guideword deleted successfully"}

    # ==================== Hazard Methods ====================
    
    async def create_hazards_bulk(
        self, 
        hazards: List[HazardCreate], 
        upload_method: str, 
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str
    ) -> BulkUploadResponse:
        """Create multiple hazards at once"""
        created_hazards = await self.hazard_repo.create_many(
            hazards, 
            upload_method, 
            uploaded_by,
            project_id,
            hazop_study_id
        )
        
        return BulkUploadResponse(
            success=True,
            data_type="hazards",
            count=len(created_hazards),
            items=[self._hazard_to_response(h).model_dump() for h in created_hazards],
            message=f"Successfully created {len(created_hazards)} hazards"
        )

    async def get_hazards_by_study(self, hazop_study_id: str) -> List[HazardResponse]:
        """Get all hazards for a study"""
        hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)
        return [self._hazard_to_response(h) for h in hazards]

    async def update_hazard(self, hazard_id: str, update_data: HazardUpdate) -> HazardResponse:
        """Update a hazard and cascade changes to mappings if hazard_id changes"""
    
        # Step 1: Get the existing hazard to check if hazard_id is changing
        existing_hazard = await self.hazard_repo.get_by_id(hazard_id)
        if not existing_hazard:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hazard not found")
    
        old_hazard_id = existing_hazard.hazard_id
        new_hazard_id = update_data.hazard_id
    
    # Step 2: Check if hazard_id is being changed
        is_hazard_id_changing = new_hazard_id is not None and new_hazard_id != old_hazard_id
    
    # Step 3: Update the hazard in the hazards collection
        hazard = await self.hazard_repo.update(hazard_id, update_data)
        if not hazard:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hazard not found")
    
    # Step 4: If hazard_id changed, cascade the update to all mappings
        if is_hazard_id_changing:
            try:
                updated_count = await self.hazard_mapping_repo.update_hazard_references(
                    hazop_study_id=existing_hazard.hazop_study_id,
                    old_hazard_id=old_hazard_id,
                    new_hazard_id=new_hazard_id
                )
                print(f"✅ Updated {updated_count} mappings: {old_hazard_id} → {new_hazard_id}")
                
            except Exception as e:
                # Log the error but don't fail the entire operation
                # The hazard is already updated, so we don't want to rollback
                print(f"⚠️ Error updating mappings: {e}")
            # You might want to use proper logging here instead of print
    
        return self._hazard_to_response(hazard)

    async def delete_hazard(self, hazard_id: str) -> dict:
        """Delete a hazard"""
        success = await self.hazard_repo.delete(hazard_id)
        if not success:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hazard not found")
        return {"message": "Hazard deleted successfully"}

    # ==================== Helper Methods ====================
    
    def _function_to_response(self, function: FunctionInDB) -> FunctionResponse:
        """Convert FunctionInDB to FunctionResponse"""
        response_dict = function.model_dump(by_alias=True)
        if "_id" in response_dict:
            response_dict["id"] = str(response_dict.pop("_id"))
        return FunctionResponse(**response_dict)

    def _guideword_to_response(self, guideword: GuidewordInDB) -> GuidewordResponse:
        """Convert GuidewordInDB to GuidewordResponse"""
        response_dict = guideword.model_dump(by_alias=True)
        if "_id" in response_dict:
            response_dict["id"] = str(response_dict.pop("_id"))
        return GuidewordResponse(**response_dict)

    def _hazard_to_response(self, hazard: HazardInDB) -> HazardResponse:
        """Convert HazardInDB to HazardResponse"""
        response_dict = hazard.model_dump(by_alias=True)
        if "_id" in response_dict:
            response_dict["id"] = str(response_dict.pop("_id"))
        return HazardResponse(**response_dict)