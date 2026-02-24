from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List, Dict, Optional
from fastapi import HTTPException, status
import asyncio
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.repos.hazop_data_repo import HazardRepository
from app.models.hazard_mapping import (
    HazardMappingCreate,
    HazardMappingUpdate,
    HazardMappingResponse,
    AddCommentRequest,
    CommentInDB,
    HazardMetadata,
)


class HazardMappingService:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.mapping_repo = HazardMappingRepository(db)
        self.hazard_repo  = HazardRepository(db)

    # =========================================================================
    # PUBLIC API
    # =========================================================================

    async def create_override(self, mapping_data: HazardMappingCreate) -> HazardMappingResponse:
        """
        Create a new hazard mapping. Deduplicates hazard IDs, validates they
        exist in the study, then builds hazard_metadata if not already provided.
        """
        mapping_data.hazard_ids = _dedup(mapping_data.hazard_ids)
        await self._validate_hazards(mapping_data.hazop_study_id, mapping_data.hazard_ids)

        if not mapping_data.hazard_metadata:
            mapping_data.hazard_metadata = self._build_hazard_metadata(
                hazard_ids=mapping_data.hazard_ids,
                override_type=getattr(mapping_data, "override_type", "manual"),
                hazard_confidences=getattr(mapping_data, "hazard_confidences", None),
                created_by=mapping_data.created_by,
            )

        return await self._to_response(await self.mapping_repo.create(mapping_data))

    async def update_override(
        self, mapping_id: str, update_data: HazardMappingUpdate
    ) -> HazardMappingResponse:
        """
        Update an existing mapping. Preserves metadata for existing hazards
        (keeping manual override types intact) and creates fresh metadata for
        newly added hazards. Metadata for removed hazards is pruned.
        """
        existing = await self.mapping_repo.get_by_id(mapping_id)
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Override not found")

        if update_data.hazard_ids is not None:
            update_data.hazard_ids = _dedup(update_data.hazard_ids)
            await self._validate_hazards(existing.hazop_study_id, update_data.hazard_ids)
            update_data.hazard_metadata = self._merge_metadata(existing, update_data)

        updated = await self.mapping_repo.update(mapping_id, update_data)
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Override not found")
        return await self._to_response(updated)

    async def get_override(
        self, hazop_study_id: str, function_id: str, guideword_id: str
    ) -> HazardMappingResponse:
        mapping = await self.mapping_repo.get_by_function_guideword(
            hazop_study_id, function_id, guideword_id
        )
        if not mapping:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No override found for this Function+Guideword pair",
            )
        return await self._to_response(mapping)

    async def get_all_overrides(self, hazop_study_id: str) -> List[HazardMappingResponse]:
        """Fetch and convert all mappings for a study concurrently."""
        mappings  = await self.mapping_repo.get_by_study_id(hazop_study_id)
        responses = await asyncio.gather(
            *[self._to_response(m) for m in mappings],
            return_exceptions=True,
        )
        results = []
        for i, r in enumerate(responses):
            if isinstance(r, Exception):
                print(f"❌ _to_response failed for mapping {i}: {r}")
            else:
                results.append(r)
        return results

    async def delete_override(
        self, hazop_study_id: str, function_id: str, guideword_id: str
    ) -> dict:
        if not await self.mapping_repo.delete_by_function_guideword(
            hazop_study_id, function_id, guideword_id
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Override not found")
        return {"message": "Override deleted successfully"}

    async def add_comment(
        self, mapping_id: str, comment_data: AddCommentRequest
    ) -> HazardMappingResponse:
        if not await self.mapping_repo.get_by_id(mapping_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping not found")

        comment = CommentInDB(
            user_id=comment_data.user_id,
            user_name=comment_data.user_name,
            text=comment_data.text,
            parent_id=comment_data.parent_id,
        )
        updated = await self.mapping_repo.add_comment(mapping_id, comment)
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Failed to add comment")
        return await self._to_response(updated)

    # =========================================================================
    # PRIVATE HELPERS
    # =========================================================================

    def _build_hazard_metadata(
        self,
        hazard_ids: List[str],
        override_type: str,
        hazard_confidences: Optional[Dict[str, float]] = None,
        created_by: Optional[str] = None,
    ) -> Dict[str, HazardMetadata]:
        """Build a fresh hazard_metadata dict from flat fields."""
        return {
            hid: HazardMetadata(
                hazard_id=hid,
                override_type=override_type,
                confidence=hazard_confidences.get(hid) if hazard_confidences else None,
                added_by=created_by,
            )
            for hid in hazard_ids
        }

    def _merge_metadata(
        self,
        existing,
        update_data: HazardMappingUpdate,
    ) -> Dict[str, HazardMetadata]:
        """
        Merge metadata for an update operation:
        - Existing hazards: preserve their metadata, applying any incoming reason override.
        - New hazards:      create fresh metadata from update_data fields.
        - Removed hazards:  pruned (not included in the returned dict).
        """
        existing_meta  = existing.hazard_metadata or {}
        incoming_meta  = update_data.hazard_metadata or {}
        merged: Dict[str, HazardMetadata] = {}

        for hazard_id in update_data.hazard_ids:
            if hazard_id in existing_meta:
                # Preserve existing entry — only update reason if explicitly provided
                base         = existing_meta[hazard_id]
                incoming     = incoming_meta.get(hazard_id)
                reason       = incoming.reason if incoming is not None and hasattr(incoming, "reason") else base.reason
                merged[hazard_id] = HazardMetadata(
                    hazard_id=base.hazard_id,
                    override_type=base.override_type,
                    confidence=base.confidence,
                    reason=reason,
                    added_by=base.added_by,
                )
            else:
                # New hazard — build metadata from the update payload
                incoming     = incoming_meta.get(hazard_id)
                confidence   = update_data.hazard_confidences.get(hazard_id) if update_data.hazard_confidences else None
                reason       = incoming.reason if incoming and hasattr(incoming, "reason") else None
                merged[hazard_id] = HazardMetadata(
                    hazard_id=hazard_id,
                    override_type=update_data.override_type or "manual",
                    confidence=confidence,
                    reason=reason,
                )

        return merged

    async def _validate_hazards(self, hazop_study_id: str, hazard_ids: List[str]):
        """Validate that all hazard IDs exist in the study (parallel fetch)."""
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
                detail=f"Hazard ID(s) not found in study: {', '.join(missing)}",
            )

    async def _to_response(self, mapping) -> HazardMappingResponse:
        """
        Convert a DB mapping document to a response, enriching each hazard entry
        with its name and metadata. All hazard lookups run concurrently.
        """
        hazard_ids       = mapping.hazard_ids or []
        existing_metadata = getattr(mapping, "hazard_metadata", None) or {}

        hazard_objects = await asyncio.gather(*[
            self.hazard_repo.get_by_hazard_id(mapping.hazop_study_id, hid)
            for hid in hazard_ids
        ])

        hazard_details = []
        for hazard_id, hazard in zip(hazard_ids, hazard_objects):
            if not hazard:
                print(f"⚠️ Hazard '{hazard_id}' not found in mapping {mapping.id}")
                continue

            detail: Dict = {
                "hazardId":   hazard.hazard_id,
                "hazardName": hazard.name,
                "mongodbId":  str(hazard.id),
            }

            if hazard_id in existing_metadata:
                meta = existing_metadata[hazard_id]
                detail["overrideType"] = meta.override_type
                if meta.confidence is not None:
                    detail["confidence"] = meta.confidence
                if meta.reason:
                    detail["reason"] = meta.reason

            hazard_details.append(detail)

        response_dict = mapping.model_dump()
        if "_id" in response_dict:
            response_dict["id"] = str(response_dict.pop("_id"))
        elif "id" in response_dict and not isinstance(response_dict["id"], str):
            response_dict["id"] = str(response_dict["id"])

        response_dict["hazard_details"] = hazard_details
        return HazardMappingResponse(**response_dict)


# =============================================================================
# MODULE HELPERS
# =============================================================================

def _dedup(ids: List[str]) -> List[str]:
    """Remove duplicates from a list while preserving order."""
    return list(dict.fromkeys(ids))