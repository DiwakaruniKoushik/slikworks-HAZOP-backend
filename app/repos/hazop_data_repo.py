# app/repos/hazop_data_repo.py

from html import entities
from unittest import result

from motor.motor_asyncio import AsyncIOMotorDatabase
from bson import ObjectId
from typing import Optional, List, TypeVar, Generic, Type, Any
from datetime import datetime
from fastapi import HTTPException, status
from app.models.hazop_data import (
    FunctionInDB,  FunctionCreate,  FunctionUpdate,
    GuidewordInDB, GuidewordCreate, GuidewordUpdate,
    HazardInDB,    HazardCreate,    HazardUpdate,
)

# Generic type aliases for the three entity families
CreateModel = TypeVar("CreateModel")
UpdateModel = TypeVar("UpdateModel")
InDBModel   = TypeVar("InDBModel")


# =============================================================================
# BASE REPOSITORY
# All three entity types (functions, guidewords, hazards) share identical
# CRUD logic — only the collection name, ID field, and model classes differ.
# =============================================================================

class _BaseRepository(Generic[CreateModel, UpdateModel, InDBModel]):
    """
    Generic repository with shared CRUD operations for HAZOP data entities.
    Subclasses provide the collection name, entity-specific ID field name,
    and the InDB model class to deserialise documents into.
    """

    _collection_name: str        # MongoDB collection name
    _id_field:        str        # e.g. "function_id", "guideword_id", "hazard_id"
    _model:           Type[Any]  # InDB model class

    def __init__(self, db: AsyncIOMotorDatabase):
        self.collection = db[self._collection_name]

    # ── Write operations ─────────────────────────────────────────────────────

    async def create(
        self,
        entity: CreateModel,
        upload_method: str,
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str,
    ) -> InDBModel:
        entity_id = getattr(entity, self._id_field)
        await self._assert_unique(hazop_study_id, entity_id)

        doc = entity.model_dump()
        doc.update(self._common_fields(project_id, hazop_study_id, upload_method, uploaded_by, order=0))

        result  = await self.collection.insert_one(doc)
        doc["_id"] = result.inserted_id
        return self._model(**doc)

    # async def create_many(
    #     self,
    #     entities: List[CreateModel],
    #     upload_method: str,
    #     uploaded_by: str,
    #     project_id: str,
    #     hazop_study_id: str,
    # ) -> List[InDBModel]:
    #     if not entities:
    #         return []

    #     ids      = [getattr(e, self._id_field) for e in entities]
    #     existing = await self.collection.find(
    #         {"hazop_study_id": hazop_study_id, self._id_field: {"$in": ids}}
    #     ).to_list(length=None)

    #     if existing:
    #         taken = [doc[self._id_field] for doc in existing]
    #         raise HTTPException(
    #             status_code=status.HTTP_400_BAD_REQUEST,
    #             detail=f"{self._id_field} already exists in this study: {taken}",
    #         )

    #     now  = datetime.utcnow()
    #     docs = []
    #     for i, entity in enumerate(entities):
    #         doc = entity.model_dump()
    #         doc.update(self._common_fields(project_id, hazop_study_id, upload_method, uploaded_by, order=i, now=now))
    #         docs.append(doc)

    #     result = await self.collection.insert_many(docs)
    #     for i, inserted_id in enumerate(result.inserted_ids):
    #         docs[i]["_id"] = inserted_id

    #     return [self._model(**doc) for doc in docs]
    
    async def create_many(
    self,
    entities: List[CreateModel],
    upload_method: str,
    uploaded_by: str,
    project_id: str,
    hazop_study_id: str,
) -> List[InDBModel]:
        if not entities:
            return []

        ids      = [getattr(e, self._id_field) for e in entities]
        existing = await self.collection.find(
            {"hazop_study_id": hazop_study_id, self._id_field: {"$in": ids}}
        ).to_list(length=None)

        existing_ids = {doc[self._id_field] for doc in existing}
    # Skip duplicates instead of raising — allows safe resync
        entities = [e for e in entities if getattr(e, self._id_field) not in existing_ids]

        if not entities:
            return []

        now  = datetime.utcnow()
        docs = []
        for i, entity in enumerate(entities):
            doc = entity.model_dump()
            doc.update(self._common_fields(project_id, hazop_study_id, upload_method, uploaded_by, order=i, now=now))
            docs.append(doc)

        result = await self.collection.insert_many(docs)
        for i, inserted_id in enumerate(result.inserted_ids):
            docs[i]["_id"] = inserted_id

        return [self._model(**doc) for doc in docs]

    async def update(self, mongo_id: str, update_data: UpdateModel) -> Optional[InDBModel]:
        if not ObjectId.is_valid(mongo_id):
            return None

        changes = {k: v for k, v in update_data.model_dump().items() if v is not None}
        if changes:
            changes["updated_at"] = datetime.utcnow()
            await self.collection.update_one({"_id": ObjectId(mongo_id)}, {"$set": changes})

        return await self.get_by_id(mongo_id)

    async def delete(self, mongo_id: str) -> bool:
        if not ObjectId.is_valid(mongo_id):
            return False
        result = await self.collection.delete_one({"_id": ObjectId(mongo_id)})
        return result.deleted_count > 0

    # ── Read operations ───────────────────────────────────────────────────────

    async def get_by_study_id(self, hazop_study_id: str) -> List[InDBModel]:
        cursor = self.collection.find({"hazop_study_id": hazop_study_id}).sort("order", 1)
        return [self._model(**doc) for doc in await cursor.to_list(length=None)]

    async def get_by_id(self, mongo_id: str) -> Optional[InDBModel]:
        if not ObjectId.is_valid(mongo_id):
            return None
        doc = await self.collection.find_one({"_id": ObjectId(mongo_id)})
        return self._model(**doc) if doc else None

    async def get_by_entity_id(self, hazop_study_id: str, entity_id: str) -> Optional[InDBModel]:
        """Look up an entity by its human-readable ID (e.g. F001, GW001, H001)."""
        doc = await self.collection.find_one(
            {"hazop_study_id": hazop_study_id, self._id_field: entity_id}
        )
        return self._model(**doc) if doc else None

    # ── Private helpers ───────────────────────────────────────────────────────

    async def _assert_unique(self, hazop_study_id: str, entity_id: str):
        existing = await self.collection.find_one(
            {"hazop_study_id": hazop_study_id, self._id_field: entity_id}
        )
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{self._id_field} '{entity_id}' already exists in this study",
            )

    @staticmethod
    def _common_fields(
        project_id: str,
        hazop_study_id: str,
        upload_method: str,
        uploaded_by: str,
        order: int,
        now: Optional[datetime] = None,
    ) -> dict:
        ts = now or datetime.utcnow()
        return {
            "project_id":     project_id,
            "hazop_study_id": hazop_study_id,
            "upload_method":  upload_method,
            "uploaded_by":    uploaded_by,
            "created_at":     ts,
            "updated_at":     ts,
            "order":          order,
        }


# =============================================================================
# CONCRETE REPOSITORIES
# =============================================================================

class FunctionRepository(_BaseRepository[FunctionCreate, FunctionUpdate, FunctionInDB]):
    _collection_name = "hazop_functions"
    _id_field        = "function_id"
    _model           = FunctionInDB

    async def get_by_function_id(self, hazop_study_id: str, function_id: str) -> Optional[FunctionInDB]:
        return await self.get_by_entity_id(hazop_study_id, function_id)


class GuidewordRepository(_BaseRepository[GuidewordCreate, GuidewordUpdate, GuidewordInDB]):
    _collection_name = "hazop_guidewords"
    _id_field        = "guideword_id"
    _model           = GuidewordInDB

    async def get_by_guideword_id(self, hazop_study_id: str, guideword_id: str) -> Optional[GuidewordInDB]:
        return await self.get_by_entity_id(hazop_study_id, guideword_id)


class HazardRepository(_BaseRepository[HazardCreate, HazardUpdate, HazardInDB]):
    _collection_name = "hazop_hazards"
    _id_field        = "hazard_id"
    _model           = HazardInDB

    async def get_by_hazard_id(self, hazop_study_id: str, hazard_id: str) -> Optional[HazardInDB]:
        return await self.get_by_entity_id(hazop_study_id, hazard_id)