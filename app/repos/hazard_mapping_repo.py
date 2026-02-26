# app/repos/hazard_mapping_repo.py

from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List, Optional, Dict, Any
from datetime import datetime
from bson import ObjectId
from pymongo import UpdateOne
from app.models.hazard_mapping import (
    HazardMappingCreate,
    HazardMappingUpdate,
    HazardMappingInDB,
    CommentInDB,
)


class HazardMappingRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.collection = db["hazard_mappings"]

    async def create(self, mapping_data: HazardMappingCreate) -> HazardMappingInDB:
        doc = mapping_data.model_dump()
        doc["created_at"] = doc["updated_at"] = datetime.utcnow()
        doc["comments"]   = []

        result  = await self.collection.insert_one(doc)
        created = await self.collection.find_one({"_id": result.inserted_id})
        return HazardMappingInDB(**created)

    async def get_by_id(self, mapping_id: str) -> Optional[HazardMappingInDB]:
        if not ObjectId.is_valid(mapping_id):
            return None
        doc = await self.collection.find_one({"_id": ObjectId(mapping_id)})
        return HazardMappingInDB(**doc) if doc else None

    async def get_by_function_guideword(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str,
    ) -> Optional[HazardMappingInDB]:
        doc = await self.collection.find_one({
            "hazop_study_id": hazop_study_id,
            "function_id":    function_id,
            "guideword_id":   guideword_id,
        })
        return HazardMappingInDB(**doc) if doc else None

    async def get_by_study_id(self, hazop_study_id: str) -> List[HazardMappingInDB]:
        cursor = self.collection.find({"hazop_study_id": hazop_study_id})
        return [HazardMappingInDB(**doc) for doc in await cursor.to_list(length=None)]

    async def update(
        self, mapping_id: str, update_data: HazardMappingUpdate
    ) -> Optional[HazardMappingInDB]:
        if not ObjectId.is_valid(mapping_id):
            return None

        changes = update_data.model_dump(exclude_unset=True)
        changes["updated_at"] = datetime.utcnow()

        result = await self.collection.find_one_and_update(
            {"_id": ObjectId(mapping_id)},
            {"$set": changes},
            return_document=True,
        )
        return HazardMappingInDB(**result) if result else None

    async def delete_by_function_guideword(
        self,
        hazop_study_id: str,
        function_id: str,
        guideword_id: str,
    ) -> bool:
        result = await self.collection.delete_one({
            "hazop_study_id": hazop_study_id,
            "function_id":    function_id,
            "guideword_id":   guideword_id,
        })
        return result.deleted_count > 0

    async def add_comment(
        self, mapping_id: str, comment: CommentInDB
    ) -> Optional[HazardMappingInDB]:
        if not ObjectId.is_valid(mapping_id):
            return None

        result = await self.collection.find_one_and_update(
            {"_id": ObjectId(mapping_id)},
            {
                "$push": {"comments": comment.model_dump()},
                "$set":  {"updated_at": datetime.utcnow()},
            },
            return_document=True,
        )
        return HazardMappingInDB(**result) if result else None

    async def bulk_upsert(
        self,
        hazop_study_id: str,
        project_id: str,
        created_by: str,
        mapping_docs: List[Dict[str, Any]],
    ) -> int:
        """
        Upsert multiple mapping documents in a single MongoDB bulk_write call.
        Each doc must contain: function_id, guideword_id, and all mapping fields.
        Returns the number of documents inserted or modified.

        This bypasses the service layer entirely — no per-hazard validation,
        no individual round trips. Designed for high-volume bulk generation.
        """
        if not mapping_docs:
            return 0

        now = datetime.utcnow()
        ops = []

        for doc in mapping_docs:
            func_id = doc["function_id"]
            gw_id   = doc["guideword_id"]

            # Fields set only on insert (don't overwrite on update)
            on_insert = {
                "project_id":     project_id,
                "hazop_study_id": hazop_study_id,
                "function_id":    func_id,
                "guideword_id":   gw_id,
                "created_by":     created_by,
                "created_at":     now,
                "comments":       [],
                "status":         "in_progress",
            }

            # Fields always overwritten
            on_set = {
                "hazard_ids":      doc.get("hazard_ids", []),
                "hazard_metadata": doc.get("hazard_metadata", {}),
                "override_type":   doc.get("override_type", "manual"),
                "notes":           doc.get("notes"),
                "updated_at":      now,
            }

            ops.append(UpdateOne(
                filter={
                    "hazop_study_id": hazop_study_id,
                    "function_id":    func_id,
                    "guideword_id":   gw_id,
                },
                update={
                    "$set":         on_set,
                    "$setOnInsert": on_insert,
                },
                upsert=True,
            ))

        result = await self.collection.bulk_write(ops, ordered=False)
        return result.upserted_count + result.modified_count

    async def update_hazard_references(
        self,
        hazop_study_id: str,
        old_hazard_id: str,
        new_hazard_id: str,
    ) -> int:
        """
        Rename a hazard ID across all mappings in a study.
        Updates both the hazard_ids array and the hazard_metadata dict keys/values.
        Returns the number of mappings updated.
        """
        mappings = await self.collection.find({
            "hazop_study_id": hazop_study_id,
            "hazard_ids":     old_hazard_id,
        }).to_list(length=None)

        updated_count = 0

        for mapping in mappings:
            new_hazard_ids = [
                new_hazard_id if hid == old_hazard_id else hid
                for hid in mapping.get("hazard_ids", [])
            ]
            new_metadata = {}
            for key, value in mapping.get("hazard_metadata", {}).items():
                new_key = new_hazard_id if key == old_hazard_id else key
                if isinstance(value, dict) and value.get("hazard_id") == old_hazard_id:
                    value = {**value, "hazard_id": new_hazard_id}
                new_metadata[new_key] = value

            await self.collection.update_one(
                {"_id": mapping["_id"]},
                {"$set": {
                    "hazard_ids":      new_hazard_ids,
                    "hazard_metadata": new_metadata,
                    "updated_at":      datetime.utcnow(),
                }},
            )
            updated_count += 1

        return updated_count