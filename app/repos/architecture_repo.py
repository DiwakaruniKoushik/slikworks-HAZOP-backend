from motor.motor_asyncio import AsyncIOMotorDatabase
from bson import ObjectId
from typing import Optional, List
from datetime import datetime
from app.models.architecture import ArchitectureInDB, ArchitectureCreate, ArchitectureUpdate

class ArchitectureRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.collection = db["architectures"]

    async def create(self, architecture: ArchitectureCreate) -> ArchitectureInDB:
        """Create a new architecture document"""
        architecture_dict = architecture.model_dump()
        architecture_dict["uploaded_at"] = datetime.utcnow()
        architecture_dict["updated_at"] = datetime.utcnow()
        
        result = await self.collection.insert_one(architecture_dict)
        architecture_dict["_id"] = result.inserted_id
        
        return ArchitectureInDB(**architecture_dict)

    async def get_by_id(self, architecture_id: str, include_file_data: bool = False) -> Optional[ArchitectureInDB]:
        """Get architecture by ID"""
        if not ObjectId.is_valid(architecture_id):
            return None
        
        projection = None if include_file_data else {"file_data": 0}
        
        architecture = await self.collection.find_one(
            {"_id": ObjectId(architecture_id)},
            projection
        )
        
        if architecture:
            return ArchitectureInDB(**architecture)
        return None

    async def get_by_study_id(self, hazop_study_id: str, include_file_data: bool = False) -> List[ArchitectureInDB]:
        """Get all architectures for a HAZOP study"""
        projection = None if include_file_data else {"file_data": 0}
        
        cursor = self.collection.find(
            {"hazop_study_id": hazop_study_id},
            projection
        ).sort("uploaded_at", -1)
        
        architectures = await cursor.to_list(length=None)
        return [ArchitectureInDB(**arch) for arch in architectures]

    async def update(self, architecture_id: str, update_data: ArchitectureUpdate) -> Optional[ArchitectureInDB]:
        """Update architecture metadata"""
        if not ObjectId.is_valid(architecture_id):
            return None
        
        update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
        
        if update_dict:
            update_dict["updated_at"] = datetime.utcnow()
            
            await self.collection.update_one(
                {"_id": ObjectId(architecture_id)},
                {"$set": update_dict}
            )
        
        return await self.get_by_id(architecture_id)

    async def toggle_visibility(self, architecture_id: str, is_visible: bool) -> Optional[ArchitectureInDB]:
        """Toggle architecture visibility"""
        if not ObjectId.is_valid(architecture_id):
            return None
        
        await self.collection.update_one(
            {"_id": ObjectId(architecture_id)},
            {
                "$set": {
                    "is_visible": is_visible,
                    "updated_at": datetime.utcnow()
                }
            }
        )
        
        return await self.get_by_id(architecture_id)

    async def delete(self, architecture_id: str) -> bool:
        """Delete an architecture"""
        if not ObjectId.is_valid(architecture_id):
            return False
        
        result = await self.collection.delete_one({"_id": ObjectId(architecture_id)})
        return result.deleted_count > 0

    async def get_visible_by_study_id(self, hazop_study_id: str) -> Optional[ArchitectureInDB]:
        """Get the currently visible architecture for a study"""
        architecture = await self.collection.find_one({
            "hazop_study_id": hazop_study_id,
            "is_visible": True
        })
        
        if architecture:
            return ArchitectureInDB(**architecture)
        return None