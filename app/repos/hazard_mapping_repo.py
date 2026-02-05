# app/repos/hazard_mapping_repo.py

from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List, Optional
from datetime import datetime
from bson import ObjectId
from app.models.hazard_mapping import (
    HazardMappingCreate,
    HazardMappingUpdate,
    HazardMappingInDB,
    CommentInDB
)


class HazardMappingRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.collection = db["hazard_mappings"]
    
    async def create(self, mapping_data: HazardMappingCreate) -> HazardMappingInDB:
        """Create a new hazard mapping"""
        mapping_dict = mapping_data.model_dump()
        mapping_dict["created_at"] = datetime.utcnow()
        mapping_dict["updated_at"] = datetime.utcnow()
        mapping_dict["comments"] = []  # Initialize empty comments
        
        print(f"💾 Creating mapping with data: {mapping_dict}")
        print(f"📊 Confidence score in dict: {mapping_dict.get('confidence_score')}")
        result = await self.collection.insert_one(mapping_dict)
        
        created = await self.collection.find_one({"_id": result.inserted_id})

        print(f"✅ Retrieved from DB: {created}")
        print(f"📊 Confidence in DB doc: {created.get('confidence_score')}")
        return HazardMappingInDB(**created)
    
    async def get_by_id(self, mapping_id: str) -> Optional[HazardMappingInDB]:
        """Get mapping by MongoDB ID"""
        if not ObjectId.is_valid(mapping_id):
            return None
        
        mapping = await self.collection.find_one({"_id": ObjectId(mapping_id)})
        return HazardMappingInDB(**mapping) if mapping else None
    
    async def get_by_function_guideword(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str
    ) -> Optional[HazardMappingInDB]:
        """Get mapping for specific Function+Guideword pair"""
        mapping = await self.collection.find_one({
            "hazop_study_id": hazop_study_id,
            "function_id": function_id,
            "guideword_id": guideword_id
        })
        return HazardMappingInDB(**mapping) if mapping else None
    
    async def get_by_study_id(self, hazop_study_id: str) -> List[HazardMappingInDB]:
        """Get all mappings for a study"""
        cursor = self.collection.find({"hazop_study_id": hazop_study_id})
        mappings = await cursor.to_list(length=None)
        return [HazardMappingInDB(**m) for m in mappings]
    
    async def update(
        self,
        mapping_id: str,
        update_data: HazardMappingUpdate
    ) -> Optional[HazardMappingInDB]:
        """Update a mapping"""
        if not ObjectId.is_valid(mapping_id):
            return None
        
        update_dict = update_data.model_dump(exclude_unset=True)
        update_dict["updated_at"] = datetime.utcnow()
        
        result = await self.collection.find_one_and_update(
            {"_id": ObjectId(mapping_id)},
            {"$set": update_dict},
            return_document=True
        )
        
        return HazardMappingInDB(**result) if result else None
    
    async def delete_by_function_guideword(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str
    ) -> bool:
        """Delete mapping for Function+Guideword pair"""
        result = await self.collection.delete_one({
            "hazop_study_id": hazop_study_id,
            "function_id": function_id,
            "guideword_id": guideword_id
        })
        return result.deleted_count > 0
    
    # ============================================================================
    # ✅ NEW METHODS - Comment Support
    # ============================================================================
    
    async def add_comment(
        self,
        mapping_id: str,
        comment: CommentInDB
    ) -> Optional[HazardMappingInDB]:
        """Add a comment to a mapping"""
        if not ObjectId.is_valid(mapping_id):
            return None
        
        result = await self.collection.find_one_and_update(
            {"_id": ObjectId(mapping_id)},
            {
                "$push": {"comments": comment.model_dump()},
                "$set": {"updated_at": datetime.utcnow()}
            },
            return_document=True
        )
        
        return HazardMappingInDB(**result) if result else None