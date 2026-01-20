from motor.motor_asyncio import AsyncIOMotorDatabase
from bson import ObjectId
from typing import Optional, List
from datetime import datetime
from fastapi import HTTPException, status
from app.models.hazard_mapping import HazardMappingInDB, HazardMappingCreate, HazardMappingUpdate


class HazardMappingRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.collection = db["hazard_mappings"]
    
    async def create(self, mapping: HazardMappingCreate) -> HazardMappingInDB:
        """Create a new hazard mapping override"""
        # Check if override already exists for this Function+Guideword pair
        existing = await self.get_by_function_guideword(
            mapping.hazop_study_id,
            mapping.function_id,
            mapping.guideword_id
        )
        
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Override already exists for Function {mapping.function_id} + Guideword {mapping.guideword_id}. Use update endpoint instead."
            )
        
        mapping_dict = mapping.model_dump()
        mapping_dict["created_at"] = datetime.utcnow()
        mapping_dict["updated_at"] = datetime.utcnow()
        
        result = await self.collection.insert_one(mapping_dict)
        mapping_dict["_id"] = result.inserted_id
        
        return HazardMappingInDB(**mapping_dict)
    
    async def get_by_id(self, mapping_id: str) -> Optional[HazardMappingInDB]:
        """Get mapping by MongoDB ID"""
        if not ObjectId.is_valid(mapping_id):
            return None
        
        mapping = await self.collection.find_one({"_id": ObjectId(mapping_id)})
        if mapping:
            return HazardMappingInDB(**mapping)
        return None
    
    async def get_by_function_guideword(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str
    ) -> Optional[HazardMappingInDB]:
        """Get override for specific Function+Guideword pair"""
        mapping = await self.collection.find_one({
            "hazop_study_id": hazop_study_id,
            "function_id": function_id,
            "guideword_id": guideword_id
        })
        
        if mapping:
            return HazardMappingInDB(**mapping)
        return None
    
    async def get_by_study_id(self, hazop_study_id: str) -> List[HazardMappingInDB]:
        """Get all overrides for a study"""
        cursor = self.collection.find({"hazop_study_id": hazop_study_id})
        mappings = await cursor.to_list(length=None)
        return [HazardMappingInDB(**m) for m in mappings]
    
    async def update(
        self,
        mapping_id: str,
        update_data: HazardMappingUpdate
    ) -> Optional[HazardMappingInDB]:
        """Update an existing mapping"""
        if not ObjectId.is_valid(mapping_id):
            return None
        
        update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
        
        if update_dict:
            update_dict["updated_at"] = datetime.utcnow()
            await self.collection.update_one(
                {"_id": ObjectId(mapping_id)},
                {"$set": update_dict}
            )
        
        return await self.get_by_id(mapping_id)
    
    async def delete(self, mapping_id: str) -> bool:
        """Delete a mapping override"""
        if not ObjectId.is_valid(mapping_id):
            return False
        
        result = await self.collection.delete_one({"_id": ObjectId(mapping_id)})
        return result.deleted_count > 0
    
    async def delete_by_function_guideword(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str
    ) -> bool:
        """Delete override for specific Function+Guideword pair"""
        result = await self.collection.delete_one({
            "hazop_study_id": hazop_study_id,
            "function_id": function_id,
            "guideword_id": guideword_id
        })
        return result.deleted_count > 0