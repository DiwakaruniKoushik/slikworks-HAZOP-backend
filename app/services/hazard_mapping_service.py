# app/services/hazard_mapping_service.py

from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List, Dict, Optional
from fastapi import HTTPException, status
from datetime import datetime
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.repos.hazop_data_repo import HazardRepository
from app.models.hazard_mapping import (
    HazardMappingCreate,
    HazardMappingUpdate,
    HazardMappingResponse,
    AddCommentRequest,
    CommentInDB,
    HazardMetadata  # ✅ Import the new model
)


class HazardMappingService:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.mapping_repo = HazardMappingRepository(db)
        self.hazard_repo = HazardRepository(db)
    
    def _build_hazard_metadata(
        self,
        hazard_ids: List[str],
        override_type: str,
        hazard_confidences: Optional[Dict[str, float]] = None,
        created_by: Optional[str] = None
    ) -> Dict[str, HazardMetadata]:
        """Build hazard_metadata dict from legacy fields"""
        metadata = {}
        for hazard_id in hazard_ids:
            confidence = None
            if hazard_confidences and hazard_id in hazard_confidences:
                confidence = hazard_confidences[hazard_id]
            
            metadata[hazard_id] = HazardMetadata(
                hazard_id=hazard_id,
                override_type=override_type,
                confidence=confidence,
                added_by=created_by
            )
        
        return metadata
    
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
    
    # ✅ Build hazard_metadata if not provided (for backward compatibility)
        if not mapping_data.hazard_metadata or len(mapping_data.hazard_metadata) == 0:
        # Check if we have old-style data (override_type, hazard_confidences)
            override_type = getattr(mapping_data, 'override_type', 'manual')
            hazard_confidences = getattr(mapping_data, 'hazard_confidences', None)
        
            mapping_data.hazard_metadata = self._build_hazard_metadata(
                hazard_ids=mapping_data.hazard_ids,
                override_type=override_type,
                hazard_confidences=hazard_confidences,
                created_by=mapping_data.created_by
            )
    
    # Create mapping
        mapping = await self.mapping_repo.create(mapping_data)
    
        return await self._to_response(mapping)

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
        
        # ✅ Build/update hazard_metadata for new or updated hazards
            if not update_data.hazard_metadata:
                update_data.hazard_metadata = {}
        
        # Preserve existing metadata
            existing_metadata = existing.hazard_metadata or {}
        
        # For each hazard in the updated list
            for hazard_id in update_data.hazard_ids:
                if hazard_id in existing_metadata:
                # Keep existing metadata
                    update_data.hazard_metadata[hazard_id] = existing_metadata[hazard_id]
                else:
                # New hazard being added - create metadata
                    confidence = None
                    if update_data.hazard_confidences and hazard_id in update_data.hazard_confidences:
                        confidence = update_data.hazard_confidences[hazard_id]
                
                # Use override_type from update_data if provided, otherwise default to "manual"
                    override_type = update_data.override_type or "manual"
                
                    update_data.hazard_metadata[hazard_id] = HazardMetadata(
                        hazard_id=hazard_id,
                        override_type=override_type,
                        confidence=confidence
                )
        
        # Remove metadata for hazards that are no longer in the mapping
            update_data.hazard_metadata = {
                h_id: meta for h_id, meta in update_data.hazard_metadata.items()
                if h_id in update_data.hazard_ids
            }
    
    # Update
        updated = await self.mapping_repo.update(mapping_id, update_data)
    
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Override not found"
            )
    
        return await self._to_response(updated)


    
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
        print(f"   hazard_metadata: {getattr(mapping, 'hazard_metadata', None)}")
    
        # Get full hazard details with per-hazard metadata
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
            
                # ✅ Add per-hazard metadata (override_type and confidence)
                if hasattr(mapping, 'hazard_metadata') and mapping.hazard_metadata:
                    if hazard_id in mapping.hazard_metadata:
                        metadata = mapping.hazard_metadata[hazard_id]
                        detail["overrideType"] = metadata.override_type
                        if metadata.confidence is not None:
                            detail["confidence"] = metadata.confidence
                        print(f"   ✅ Added metadata for {hazard_id}: type={metadata.override_type}, confidence={metadata.confidence}")
                    else:
                        print(f"   ⚠️ No metadata for {hazard_id}")
                else:
                    print(f"   ⚠️ No hazard_metadata in mapping")
                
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