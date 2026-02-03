# app/repos/hazop_data_repo.py

"""
HAZOP Data Repositories
Handles database operations for Functions, Guidewords, and Hazards
"""

from motor.motor_asyncio import AsyncIOMotorDatabase
from bson import ObjectId
from typing import Optional, List
from datetime import datetime
from fastapi import HTTPException, status
from app.models.hazop_data import (
    FunctionInDB, FunctionCreate, FunctionUpdate,
    GuidewordInDB, GuidewordCreate, GuidewordUpdate,
    HazardInDB, HazardCreate, HazardUpdate
)

class FunctionRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.collection = db["hazop_functions"]

    async def create(
        self, 
        function: FunctionCreate, 
        upload_method: str, 
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str
    ) -> FunctionInDB:
        """Create a new function"""
        # Check if function_id already exists for this study
        existing = await self.collection.find_one({
            "hazop_study_id": hazop_study_id,
            "function_id": function.function_id
        })
        
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Function with ID '{function.function_id}' already exists in this study"
            )
        
        # Build complete document
        function_dict = function.model_dump()
        function_dict.update({
            "project_id": project_id,
            "hazop_study_id": hazop_study_id,
            "created_at": datetime.utcnow(),
            "updated_at": datetime.utcnow(),
            "upload_method": upload_method,
            "uploaded_by": uploaded_by,
            "order": 0,
        })
        
        result = await self.collection.insert_one(function_dict)
        function_dict["_id"] = result.inserted_id
        
        return FunctionInDB(**function_dict)

    async def create_many(
        self, 
        functions: List[FunctionCreate], 
        upload_method: str, 
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str
    ) -> List[FunctionInDB]:
        """Create multiple functions"""
        if not functions:
            return []
        
        # Check for existing function_ids
        function_ids = [f.function_id for f in functions]
        
        existing = await self.collection.find({
            "hazop_study_id": hazop_study_id,
            "function_id": {"$in": function_ids}
        }).to_list(length=None)
        
        if existing:
            existing_ids = [f["function_id"] for f in existing]
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Functions with IDs {existing_ids} already exist in this study"
            )
        
        # Build complete documents
        now = datetime.utcnow()
        functions_dict = []
        for i, func in enumerate(functions):
            func_dict = func.model_dump()
            func_dict.update({
                "project_id": project_id,
                "hazop_study_id": hazop_study_id,
                "created_at": now,
                "updated_at": now,
                "upload_method": upload_method,
                "uploaded_by": uploaded_by,
                "order": i,
            })
            functions_dict.append(func_dict)
        
        result = await self.collection.insert_many(functions_dict)
        
        for i, inserted_id in enumerate(result.inserted_ids):
            functions_dict[i]["_id"] = inserted_id
        
        return [FunctionInDB(**func) for func in functions_dict]

    async def get_by_study_id(self, hazop_study_id: str) -> List[FunctionInDB]:
        """Get all functions for a study"""
        cursor = self.collection.find({"hazop_study_id": hazop_study_id}).sort("order", 1)
        functions = await cursor.to_list(length=None)
        return [FunctionInDB(**func) for func in functions]

    async def get_by_id(self, function_id: str) -> Optional[FunctionInDB]:
        """Get function by MongoDB ID"""
        if not ObjectId.is_valid(function_id):
            return None
        
        function = await self.collection.find_one({"_id": ObjectId(function_id)})
        if function:
            return FunctionInDB(**function)
        return None

    async def update(self, function_id: str, update_data: FunctionUpdate) -> Optional[FunctionInDB]:
        """Update a function"""
        if not ObjectId.is_valid(function_id):
            return None
        
        update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
        
        if update_dict:
            update_dict["updated_at"] = datetime.utcnow()
            await self.collection.update_one(
                {"_id": ObjectId(function_id)},
                {"$set": update_dict}
            )
        
        return await self.get_by_id(function_id)

    async def delete(self, function_id: str) -> bool:
        """Delete a function"""
        if not ObjectId.is_valid(function_id):
            return False
        
        result = await self.collection.delete_one({"_id": ObjectId(function_id)})

        return result.deleted_count > 0
    
    async def get_by_function_id(
        self, 
        hazop_study_id: str, 
        function_id: str
    ) -> Optional[FunctionInDB]:
        """
        Get function by custom function_id (e.g., F001)
        
        Args:
            hazop_study_id: HAZOP study ID
            function_id: Custom function ID (e.g., F001)
        """
        function = await self.collection.find_one({
            "hazop_study_id": hazop_study_id,
            "function_id": function_id
        })
        return FunctionInDB(**function) if function else None


class GuidewordRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.collection = db["hazop_guidewords"]

    async def create(
        self, 
        guideword: GuidewordCreate, 
        upload_method: str, 
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str
    ) -> GuidewordInDB:
        """Create a new guideword"""
        existing = await self.collection.find_one({
            "hazop_study_id": hazop_study_id,
            "guideword_id": guideword.guideword_id
        })
        
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Guideword with ID '{guideword.guideword_id}' already exists in this study"
            )
        
        guideword_dict = guideword.model_dump()
        guideword_dict.update({
            "project_id": project_id,
            "hazop_study_id": hazop_study_id,
            "created_at": datetime.utcnow(),
            "updated_at": datetime.utcnow(),
            "upload_method": upload_method,
            "uploaded_by": uploaded_by,
            "order": 0,
        })
        
        result = await self.collection.insert_one(guideword_dict)
        guideword_dict["_id"] = result.inserted_id
        
        return GuidewordInDB(**guideword_dict)

    async def create_many(
        self, 
        guidewords: List[GuidewordCreate], 
        upload_method: str, 
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str
    ) -> List[GuidewordInDB]:
        """Create multiple guidewords"""
        if not guidewords:
            return []
        
        guideword_ids = [g.guideword_id for g in guidewords]
        
        existing = await self.collection.find({
            "hazop_study_id": hazop_study_id,
            "guideword_id": {"$in": guideword_ids}
        }).to_list(length=None)
        
        if existing:
            existing_ids = [g["guideword_id"] for g in existing]
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Guidewords with IDs {existing_ids} already exist in this study"
            )
        
        now = datetime.utcnow()
        guidewords_dict = []
        for i, gw in enumerate(guidewords):
            gw_dict = gw.model_dump()
            gw_dict.update({
                "project_id": project_id,
                "hazop_study_id": hazop_study_id,
                "created_at": now,
                "updated_at": now,
                "upload_method": upload_method,
                "uploaded_by": uploaded_by,
                "order": i,
            })
            guidewords_dict.append(gw_dict)
        
        result = await self.collection.insert_many(guidewords_dict)
        
        for i, inserted_id in enumerate(result.inserted_ids):
            guidewords_dict[i]["_id"] = inserted_id
        
        return [GuidewordInDB(**gw) for gw in guidewords_dict]

    async def get_by_study_id(self, hazop_study_id: str) -> List[GuidewordInDB]:
        """Get all guidewords for a study"""
        cursor = self.collection.find({"hazop_study_id": hazop_study_id}).sort("order", 1)
        guidewords = await cursor.to_list(length=None)
        return [GuidewordInDB(**gw) for gw in guidewords]

    async def get_by_id(self, guideword_id: str) -> Optional[GuidewordInDB]:
        """Get guideword by MongoDB ID"""
        if not ObjectId.is_valid(guideword_id):
            return None
        
        guideword = await self.collection.find_one({"_id": ObjectId(guideword_id)})
        if guideword:
            return GuidewordInDB(**guideword)
        return None

    async def update(self, guideword_id: str, update_data: GuidewordUpdate) -> Optional[GuidewordInDB]:
        """Update a guideword"""
        if not ObjectId.is_valid(guideword_id):
            return None
        
        update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
        
        if update_dict:
            update_dict["updated_at"] = datetime.utcnow()
            await self.collection.update_one(
                {"_id": ObjectId(guideword_id)},
                {"$set": update_dict}
            )
        
        return await self.get_by_id(guideword_id)

    async def delete(self, guideword_id: str) -> bool:
        """Delete a guideword"""
        if not ObjectId.is_valid(guideword_id):
            return False
        
        result = await self.collection.delete_one({"_id": ObjectId(guideword_id)})
        return result.deleted_count > 0
    
    async def get_by_guideword_id(
        self, 
        hazop_study_id: str, 
        guideword_id: str
    ) -> Optional[GuidewordInDB]:
        """
        Get guideword by custom guideword_id (e.g., GW001)
        
        Args:
            hazop_study_id: HAZOP study ID
            guideword_id: Custom guideword ID (e.g., GW001)
        """
        guideword = await self.collection.find_one({
            "hazop_study_id": hazop_study_id,
            "guideword_id": guideword_id
        })
        return GuidewordInDB(**guideword) if guideword else None


class HazardRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.collection = db["hazop_hazards"]

    async def create(
        self, 
        hazard: HazardCreate, 
        upload_method: str, 
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str
    ) -> HazardInDB:
        """Create a new hazard"""
        existing = await self.collection.find_one({
            "hazop_study_id": hazop_study_id,
            "hazard_id": hazard.hazard_id
        })
        
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Hazard with ID '{hazard.hazard_id}' already exists in this study"
            )
        
        hazard_dict = hazard.model_dump()
        hazard_dict.update({
            "project_id": project_id,
            "hazop_study_id": hazop_study_id,
            "created_at": datetime.utcnow(),
            "updated_at": datetime.utcnow(),
            "upload_method": upload_method,
            "uploaded_by": uploaded_by,
            "order": 0,
        })
        
        result = await self.collection.insert_one(hazard_dict)
        hazard_dict["_id"] = result.inserted_id
        
        return HazardInDB(**hazard_dict)

    async def create_many(
        self, 
        hazards: List[HazardCreate], 
        upload_method: str, 
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str
    ) -> List[HazardInDB]:
        """Create multiple hazards"""
        if not hazards:
            return []
        
        hazard_ids = [h.hazard_id for h in hazards]
        
        existing = await self.collection.find({
            "hazop_study_id": hazop_study_id,
            "hazard_id": {"$in": hazard_ids}
        }).to_list(length=None)
        
        if existing:
            existing_ids = [h["hazard_id"] for h in existing]
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Hazards with IDs {existing_ids} already exist in this study"
            )
        
        now = datetime.utcnow()
        hazards_dict = []
        for i, hazard in enumerate(hazards):
            hazard_dict = hazard.model_dump()
            hazard_dict.update({
                "project_id": project_id,
                "hazop_study_id": hazop_study_id,
                "created_at": now,
                "updated_at": now,
                "upload_method": upload_method,
                "uploaded_by": uploaded_by,
                "order": i,
            })
            hazards_dict.append(hazard_dict)
        
        result = await self.collection.insert_many(hazards_dict)
        
        for i, inserted_id in enumerate(result.inserted_ids):
            hazards_dict[i]["_id"] = inserted_id
        
        return [HazardInDB(**h) for h in hazards_dict]

    async def get_by_study_id(self, hazop_study_id: str) -> List[HazardInDB]:
        """Get all hazards for a study"""
        cursor = self.collection.find({"hazop_study_id": hazop_study_id}).sort("order", 1)
        hazards = await cursor.to_list(length=None)
        return [HazardInDB(**h) for h in hazards]

    async def get_by_id(self, hazard_id: str) -> Optional[HazardInDB]:
        """Get hazard by MongoDB ID"""
        if not ObjectId.is_valid(hazard_id):
            return None
        
        hazard = await self.collection.find_one({"_id": ObjectId(hazard_id)})
        if hazard:
            return HazardInDB(**hazard)
        return None

    async def update(self, hazard_id: str, update_data: HazardUpdate) -> Optional[HazardInDB]:
        """Update a hazard"""
        if not ObjectId.is_valid(hazard_id):
            return None
        
        update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
        
        if update_dict:
            update_dict["updated_at"] = datetime.utcnow()
            await self.collection.update_one(
                {"_id": ObjectId(hazard_id)},
                {"$set": update_dict}
            )
        
        return await self.get_by_id(hazard_id)

    async def delete(self, hazard_id: str) -> bool:
        """Delete a hazard"""
        if not ObjectId.is_valid(hazard_id):
            return False
        
        result = await self.collection.delete_one({"_id": ObjectId(hazard_id)})
        return result.deleted_count > 0
    
    async def get_by_hazard_id(
        self, 
        hazop_study_id: str, 
        hazard_id: str
    ) -> Optional[HazardInDB]:
        """
        Get hazard by custom hazard_id (e.g., H001)
        
        Args:
            hazop_study_id: HAZOP study ID
            hazard_id: Custom hazard ID (e.g., H001)
        """
        hazard = await self.collection.find_one({
            "hazop_study_id": hazop_study_id,
            "hazard_id": hazard_id
        })
        return HazardInDB(**hazard) if hazard else None