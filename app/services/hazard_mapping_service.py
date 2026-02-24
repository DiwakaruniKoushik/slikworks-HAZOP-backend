from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List, Dict, Optional
from fastapi import HTTPException, status
from datetime import datetime
import asyncio
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.repos.hazop_data_repo import HazardRepository
from app.models.hazard_mapping import (
    HazardMappingCreate,
    HazardMappingUpdate,
    HazardMappingResponse,
    AddCommentRequest,
    CommentInDB,
    HazardMetadata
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
        """Build hazard_metadata dict from legacy fields."""
        metadata = {}
        for hazard_id in hazard_ids:
            confidence = hazard_confidences.get(hazard_id) if hazard_confidences else None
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
        """Create a new hazard mapping override."""
        print(f"📝 CREATE OVERRIDE called with hazard_ids: {mapping_data.hazard_ids}")

        if mapping_data.hazard_ids:
            original_count = len(mapping_data.hazard_ids)
            mapping_data.hazard_ids = list(dict.fromkeys(mapping_data.hazard_ids))
            if len(mapping_data.hazard_ids) < original_count:
                print(f"⚠️ Removed {original_count - len(mapping_data.hazard_ids)} duplicate hazard IDs")

        await self._validate_hazards(mapping_data.hazop_study_id, mapping_data.hazard_ids)

        if not mapping_data.hazard_metadata or len(mapping_data.hazard_metadata) == 0:
            override_type = getattr(mapping_data, 'override_type', 'manual')
            hazard_confidences = getattr(mapping_data, 'hazard_confidences', None)
            mapping_data.hazard_metadata = self._build_hazard_metadata(
                hazard_ids=mapping_data.hazard_ids,
                override_type=override_type,
                hazard_confidences=hazard_confidences,
                created_by=mapping_data.created_by
            )

        mapping = await self.mapping_repo.create(mapping_data)
        return await self._to_response(mapping)

    async def update_override(
        self,
        mapping_id: str,
        update_data: HazardMappingUpdate
    ) -> HazardMappingResponse:
        """Update an existing override — preserves existing hazard metadata (manual overrides)."""
        existing = await self.mapping_repo.get_by_id(mapping_id)
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Override not found"
            )

        if update_data.hazard_ids:
            original_count = len(update_data.hazard_ids)
            update_data.hazard_ids = list(dict.fromkeys(update_data.hazard_ids))
            if len(update_data.hazard_ids) < original_count:
                print(f"⚠️ Removed {original_count - len(update_data.hazard_ids)} duplicate hazard IDs during update")

            await self._validate_hazards(existing.hazop_study_id, update_data.hazard_ids)

            if not update_data.hazard_metadata:
                update_data.hazard_metadata = {}

            existing_metadata = existing.hazard_metadata or {}

            for hazard_id in update_data.hazard_ids:
                if hazard_id in existing_metadata:
                    # ✅ Preserve existing metadata — keeps manual override_type intact
                    merged = existing_metadata[hazard_id]
                    
                    # If called explicitly passed hazard_metadata with a reason for this, hazard (including empty string to clear it), apply that reason
                    incoming_meta = (update_data.hazard_metadata or {}).get(hazard_id)
                    if incoming_meta is not None and hasattr(incoming_meta, "reason"):
                        merged = HazardMetadata(
                            hazard_id=merged.hazard_id,
                            override_type = merged.override_type,
                            confidence = merged.confidence,
                            reason = incoming_meta.reason,
                            added_by = merged.added_by,
                        )
                    
                    update_data.hazard_metadata[hazard_id] = merged
                else:
                    # New hazard being added — create metadata
                    confidence = (
                        update_data.hazard_confidences.get(hazard_id)
                        if update_data.hazard_confidences else None
                    )
                    override_type = update_data.override_type or "manual"
                    incoming_meta = (update_data.hazard_metadata or {}).get(hazard_id)
                    reason = incoming_meta.reason if incoming_meta and hasattr(incoming_meta, "reason") else None
                    update_data.hazard_metadata[hazard_id] = HazardMetadata(
                        hazard_id=hazard_id,
                        override_type=override_type,
                        confidence=confidence,
                        reason = reason
                    )

            # Remove metadata for hazards no longer in the mapping
            update_data.hazard_metadata = {
                h_id: meta for h_id, meta in update_data.hazard_metadata.items()
                if h_id in update_data.hazard_ids
            }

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
        """Get override for specific Function+Guideword pair."""
        mapping = await self.mapping_repo.get_by_function_guideword(
            hazop_study_id, function_id, guideword_id
        )
        if not mapping:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No override found for this Function+Guideword pair"
            )
        return await self._to_response(mapping)

    async def get_all_overrides(self, hazop_study_id: str) -> List[HazardMappingResponse]:
        """Get all overrides for a study — processes all mappings concurrently."""
        mappings = await self.mapping_repo.get_by_study_id(hazop_study_id)

        # ✅ Process all mappings in parallel instead of sequentially
        responses = await asyncio.gather(
            *[self._to_response(mapping) for mapping in mappings],
            return_exceptions=True
        )

        # Filter out any exceptions, log them
        results = []
        for i, r in enumerate(responses):
            if isinstance(r, Exception):
                print(f"❌ _to_response failed for mapping {i}: {r}")
            else:
                results.append(r)

        return results

    async def delete_override(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str
    ) -> dict:
        """Delete override for Function+Guideword pair."""
        success = await self.mapping_repo.delete_by_function_guideword(
            hazop_study_id, function_id, guideword_id
        )
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Override not found"
            )
        return {"message": "Override deleted successfully"}

    async def add_comment(
        self,
        mapping_id: str,
        comment_data: AddCommentRequest
    ) -> HazardMappingResponse:
        """Add a comment to a mapping."""
        existing = await self.mapping_repo.get_by_id(mapping_id)
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Mapping not found"
            )
        comment = CommentInDB(
            user_id=comment_data.user_id,
            user_name=comment_data.user_name,
            text=comment_data.text,
            parent_id=comment_data.parent_id
        )
        updated = await self.mapping_repo.add_comment(mapping_id, comment)
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Failed to add comment"
            )
        return await self._to_response(updated)

    async def _validate_hazards(self, hazop_study_id: str, hazard_ids: List[str]):
        """
        Validate that all hazard IDs exist in the study.
        ✅ Fetches all hazards in parallel instead of sequentially.
        """
        if not hazard_ids:
            return

        results = await asyncio.gather(*[
            self.hazard_repo.get_by_hazard_id(hazop_study_id, hid)
            for hid in hazard_ids
        ])

        missing = [hazard_ids[i] for i, h in enumerate(results) if not h]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Hazard ID(s) not found in study: {', '.join(missing)}"
            )

    async def _to_response(self, mapping) -> HazardMappingResponse:
        """
        Convert DB model to response with full hazard details.
        ✅ Fetches all hazard details in parallel instead of sequentially.
        ✅ Debug prints removed to eliminate log noise and latency.
        """
        hazard_ids = mapping.hazard_ids or []
        existing_metadata = getattr(mapping, 'hazard_metadata', None) or {}

        # ✅ Fetch all hazards for this mapping concurrently
        hazard_objects = await asyncio.gather(*[
            self.hazard_repo.get_by_hazard_id(mapping.hazop_study_id, hid)
            for hid in hazard_ids
        ])

        hazard_details = []
        for hazard_id, hazard in zip(hazard_ids, hazard_objects):
            if not hazard:
                print(f"⚠️ Hazard '{hazard_id}' not found in mapping {mapping.id}")
                continue

            detail = {
                "hazardId": hazard.hazard_id,
                "hazardName": hazard.name,
                "mongodbId": str(hazard.id),
            }

            if hazard_id in existing_metadata:
                meta = existing_metadata[hazard_id]
                detail["overrideType"] = meta.override_type
                if meta.confidence is not None:
                    detail["confidence"] = meta.confidence
                if meta.reason:                                 # ✅ NEW
                    detail["reason"] = meta.reason

            hazard_details.append(detail)

        response_dict = mapping.model_dump()
        if "_id" in response_dict:
            response_dict["id"] = str(response_dict.pop("_id"))
        elif "id" in response_dict and not isinstance(response_dict["id"], str):
            response_dict["id"] = str(response_dict["id"])

        response_dict["hazard_details"] = hazard_details
        return HazardMappingResponse(**response_dict)