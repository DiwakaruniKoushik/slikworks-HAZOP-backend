# app/services/hazard_mapping_service.py

from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List, Dict
from fastapi import HTTPException, status
from datetime import datetime
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.repos.hazop_data_repo import HazardRepository
from app.models.hazard_mapping import (
    HazardMappingCreate,
    HazardMappingUpdate,
    HazardMappingResponse,
    AddCommentRequest,
    CommentInDB
)


class HazardMappingService:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.mapping_repo = HazardMappingRepository(db)
        self.hazard_repo = HazardRepository(db)
    
    async def create_override(
        self,
        mapping_data: HazardMappingCreate
    ) -> HazardMappingResponse:
        """Create a new hazard mapping override"""
        # Validate that all hazard IDs exist
        await self._validate_hazards(
            mapping_data.hazop_study_id,
            mapping_data.hazard_ids
        )
        
        # Create mapping
        mapping = await self.mapping_repo.create(mapping_data)
        
        # Get full hazard details
        return await self._to_response(mapping)
    
    async def get_override(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str
    ) -> HazardMappingResponse:
        """Get override for specific Function+Guideword pair"""
        mapping = await self.mapping_repo.get_by_function_guideword(
            hazop_study_id,
            function_id,
            guideword_id
        )
        
        if not mapping:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No override found for this Function+Guideword pair"
            )
        
        return await self._to_response(mapping)
    
    async def get_all_overrides(self, hazop_study_id: str) -> List[HazardMappingResponse]:
        """Get all overrides for a study"""
        mappings = await self.mapping_repo.get_by_study_id(hazop_study_id)
        
        responses = []
        for mapping in mappings:
            responses.append(await self._to_response(mapping))
        
        return responses
    
    async def update_override(
        self,
        mapping_id: str,
        update_data: HazardMappingUpdate
    ) -> HazardMappingResponse:
        """Update an existing override"""
        # Get existing mapping
        existing = await self.mapping_repo.get_by_id(mapping_id)
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Override not found"
            )
        
        # Validate hazard IDs if provided
        if update_data.hazard_ids:
            await self._validate_hazards(
                existing.hazop_study_id,
                update_data.hazard_ids
            )
        
        # Update
        updated = await self.mapping_repo.update(mapping_id, update_data)
        
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Override not found"
            )
        
        return await self._to_response(updated)
    
    async def delete_override(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str
    ) -> dict:
        """Delete override for Function+Guideword pair"""
        success = await self.mapping_repo.delete_by_function_guideword(
            hazop_study_id,
            function_id,
            guideword_id
        )
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Override not found"
            )
        
        return {"message": "Override deleted successfully"}
    
    # ============================================================================
    # NEW METHODS - Comment Management
    # ============================================================================
    
    async def add_comment(
        self,
        mapping_id: str,
        comment_data: AddCommentRequest
    ) -> HazardMappingResponse:
        """Add a comment to a mapping"""
        # Get existing mapping
        existing = await self.mapping_repo.get_by_id(mapping_id)
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Mapping not found"
            )
        
        # Create comment
        comment = CommentInDB(
            user_id=comment_data.user_id,
            user_name=comment_data.user_name,
            text=comment_data.text,
            parent_id=comment_data.parent_id
        )
        
        # Add comment to mapping
        updated = await self.mapping_repo.add_comment(mapping_id, comment)
        
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Failed to add comment"
            )
        
        return await self._to_response(updated)
    
    # ============================================================================
    # Helper Methods
    # ============================================================================
    
    async def _validate_hazards(self, hazop_study_id: str, hazard_ids: List[str]):
        """Validate that all hazard IDs exist in the study"""
        for hazard_id in hazard_ids:
            hazard = await self.hazard_repo.get_by_hazard_id(hazop_study_id, hazard_id)
            if not hazard:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Hazard with ID '{hazard_id}' not found in study"
                )
    
    async def _to_response(self, mapping) -> HazardMappingResponse:
        """Convert DB model to response with full hazard details"""
        print(f"🔍 _to_response called for mapping {mapping.id}")
        print(f"   hazard_ids in mapping: {mapping.hazard_ids}")
        print(f"   hazard_confidences: {getattr(mapping, 'hazard_confidences', None)}")
    
        # Get full hazard details with per-hazard confidence
        hazard_details = []
        for hazard_id in mapping.hazard_ids:
            hazard = await self.hazard_repo.get_by_hazard_id(
                mapping.hazop_study_id,
                hazard_id
            )
            if hazard:
                detail = {
                    "hazardId": hazard.hazard_id,
                    "hazardName": hazard.name,
                    "mongodbId": str(hazard.id)
                }
            
            # ✅ Add per-hazard confidence if available
                if hasattr(mapping, 'hazard_confidences') and mapping.hazard_confidences and hazard_id in mapping.hazard_confidences:
                    detail["confidence"] = mapping.hazard_confidences[hazard_id]
                    print(f"   ✅ Added confidence for {hazard_id}: {detail['confidence']}")
                else:
                    print(f"   ⚠️ No confidence for {hazard_id}")
                
                hazard_details.append(detail)
            else:
                print(f"⚠️ Hazard ID '{hazard_id}' not found for mapping {mapping.id}")
    
    # Handle both _id and id fields
        response_dict = mapping.model_dump()
    
        if "_id" in response_dict:
            response_dict["id"] = str(response_dict.pop("_id"))
        elif "id" in response_dict and not isinstance(response_dict["id"], str):
            response_dict["id"] = str(response_dict["id"])

        response_dict["hazard_details"] = hazard_details
    
        print(f"📦 Final response hazard_details: {hazard_details}")
    
        return HazardMappingResponse(**response_dict)