# app/services/hazop_data_service.py

from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import List
from fastapi import HTTPException, status
from app.repos.hazop_data_repo import FunctionRepository, GuidewordRepository, HazardRepository
from app.repos.hazard_mapping_repo import HazardMappingRepository
from app.models.hazop_data import (
    FunctionCreate, FunctionUpdate, FunctionResponse,
    GuidewordCreate, GuidewordUpdate, GuidewordResponse,
    HazardCreate, HazardUpdate, HazardResponse,
    BulkUploadResponse, FunctionInDB, HazardInDB, GuidewordInDB,
)


class HazopDataService:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.function_repo       = FunctionRepository(db)
        self.guideword_repo      = GuidewordRepository(db)
        self.hazard_repo         = HazardRepository(db)
        self.hazard_mapping_repo = HazardMappingRepository(db)

    # =========================================================================
    # FUNCTIONS
    # =========================================================================

    async def create_functions_bulk(
        self,
        functions: List[FunctionCreate],
        upload_method: str,
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str,
    ) -> BulkUploadResponse:
        created = await self.function_repo.create_many(
            functions, upload_method, uploaded_by, project_id, hazop_study_id
        )
        return BulkUploadResponse(
            success=True,
            data_type="functions",
            count=len(created),
            items=[self._function_to_response(f).model_dump() for f in created],
            message=f"Successfully created {len(created)} functions",
        )

    async def get_functions_by_study(self, hazop_study_id: str) -> List[FunctionResponse]:
        functions = await self.function_repo.get_by_study_id(hazop_study_id)
        return [self._function_to_response(f) for f in functions]

    async def update_function(self, function_id: str, update_data: FunctionUpdate) -> FunctionResponse:
        function = await self.function_repo.update(function_id, update_data)
        if not function:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")
        return self._function_to_response(function)

    async def delete_function(self, function_id: str) -> dict:
        if not await self.function_repo.delete(function_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Function not found")
        return {"message": "Function deleted successfully"}

    # =========================================================================
    # GUIDEWORDS
    # =========================================================================

    async def create_guidewords_bulk(
        self,
        guidewords: List[GuidewordCreate],
        upload_method: str,
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str,
    ) -> BulkUploadResponse:
        created = await self.guideword_repo.create_many(
            guidewords, upload_method, uploaded_by, project_id, hazop_study_id
        )
        return BulkUploadResponse(
            success=True,
            data_type="guidewords",
            count=len(created),
            items=[self._guideword_to_response(g).model_dump() for g in created],
            message=f"Successfully created {len(created)} guidewords",
        )

    async def get_guidewords_by_study(self, hazop_study_id: str) -> List[GuidewordResponse]:
        guidewords = await self.guideword_repo.get_by_study_id(hazop_study_id)
        return [self._guideword_to_response(g) for g in guidewords]

    async def update_guideword(self, guideword_id: str, update_data: GuidewordUpdate) -> GuidewordResponse:
        guideword = await self.guideword_repo.update(guideword_id, update_data)
        if not guideword:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guideword not found")
        return self._guideword_to_response(guideword)

    async def delete_guideword(self, guideword_id: str) -> dict:
        if not await self.guideword_repo.delete(guideword_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Guideword not found")
        return {"message": "Guideword deleted successfully"}

    # =========================================================================
    # HAZARDS
    # =========================================================================

    async def create_hazards_bulk(
        self,
        hazards: List[HazardCreate],
        upload_method: str,
        uploaded_by: str,
        project_id: str,
        hazop_study_id: str,
    ) -> BulkUploadResponse:
        created = await self.hazard_repo.create_many(
            hazards, upload_method, uploaded_by, project_id, hazop_study_id
        )
        return BulkUploadResponse(
            success=True,
            data_type="hazards",
            count=len(created),
            items=[self._hazard_to_response(h).model_dump() for h in created],
            message=f"Successfully created {len(created)} hazards",
        )

    async def get_hazards_by_study(self, hazop_study_id: str) -> List[HazardResponse]:
        hazards = await self.hazard_repo.get_by_study_id(hazop_study_id)
        return [self._hazard_to_response(h) for h in hazards]

    async def update_hazard(self, hazard_id: str, update_data: HazardUpdate) -> HazardResponse:
        """
        Update a hazard. If the hazard_id label is changing, cascade the rename
        to all mapping documents that reference the old ID.
        The hazard update is not rolled back if the cascade fails.
        """
        existing = await self.hazard_repo.get_by_id(hazard_id)
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hazard not found")

        old_hazard_id = existing.hazard_id
        is_id_changing = update_data.hazard_id is not None and update_data.hazard_id != old_hazard_id

        hazard = await self.hazard_repo.update(hazard_id, update_data)
        if not hazard:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hazard not found")

        if is_id_changing:
            try:
                await self.hazard_mapping_repo.update_hazard_references(
                    hazop_study_id=existing.hazop_study_id,
                    old_hazard_id=old_hazard_id,
                    new_hazard_id=update_data.hazard_id,
                )
            except Exception as e:
                print(f"⚠️ Failed to cascade hazard ID rename to mappings: {e}")

        return self._hazard_to_response(hazard)

    async def delete_hazard(self, hazard_id: str) -> dict:
        if not await self.hazard_repo.delete(hazard_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hazard not found")
        return {"message": "Hazard deleted successfully"}

    # =========================================================================
    # RESPONSE CONVERTERS
    # Strips the MongoDB _id alias and returns the appropriate response model.
    # =========================================================================

    def _function_to_response(self, function: FunctionInDB) -> FunctionResponse:
        data = function.model_dump(by_alias=True)
        if "_id" in data:
            data["id"] = str(data.pop("_id"))
        return FunctionResponse(**data)

    def _guideword_to_response(self, guideword: GuidewordInDB) -> GuidewordResponse:
        data = guideword.model_dump(by_alias=True)
        if "_id" in data:
            data["id"] = str(data.pop("_id"))
        return GuidewordResponse(**data)

    def _hazard_to_response(self, hazard: HazardInDB) -> HazardResponse:
        data = hazard.model_dump(by_alias=True)
        if "_id" in data:
            data["id"] = str(data.pop("_id"))
        return HazardResponse(**data)