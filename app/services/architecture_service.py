from motor.motor_asyncio import AsyncIOMotorDatabase
from typing import Optional, List
from app.repos.architecture_repo import ArchitectureRepository
from app.models.architecture import (
    ArchitectureCreate,
    ArchitectureUpdate,
    ArchitectureInDB,
    ArchitectureResponse
)
from fastapi import HTTPException, status

class ArchitectureService:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.repo = ArchitectureRepository(db)

    def _to_response(
        self, 
        architecture: ArchitectureInDB, 
        include_file_data: bool = False
    ) -> ArchitectureResponse:
        """
        Convert DB model to response model
        
        Pydantic will automatically convert snake_case to camelCase
        based on the alias_generator in ArchitectureResponse
        """
        # Get dict with snake_case keys from DB model
        response_dict = architecture.model_dump(by_alias=True)
        
        # Convert _id to id
        if "_id" in response_dict:
            response_dict["id"] = str(response_dict.pop("_id"))
        elif "id" in response_dict and not isinstance(response_dict["id"], str):
            response_dict["id"] = str(response_dict["id"])
        
        # Remove file_data if not requested
        if not include_file_data:
            response_dict.pop("file_data", None)
        
        # ✅ ArchitectureResponse will automatically convert to camelCase
        # when serialized to JSON (thanks to by_alias=True in model_config)
        return ArchitectureResponse(**response_dict)

    async def upload_architecture(
        self, 
        architecture_data: ArchitectureCreate
    ) -> ArchitectureResponse:
        """Upload a new architecture"""
        # Validate file size (e.g., max 10MB)
        max_size = 10 * 1024 * 1024  # 10MB
        if architecture_data.file_size > max_size:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File size exceeds maximum allowed size of {max_size} bytes"
            )
        
        # Create architecture (snake_case in DB)
        architecture = await self.repo.create(architecture_data)
        
        # Return response (will be camelCase in JSON)
        return self._to_response(architecture, include_file_data=True)

    async def get_architectures_by_study(
        self,
        hazop_study_id: str,
        include_file_data: bool = False
    ) -> List[ArchitectureResponse]:
        """Get all architectures for a study"""
        architectures = await self.repo.get_by_study_id(
            hazop_study_id, 
            include_file_data
        )
        return [
            self._to_response(arch, include_file_data) 
            for arch in architectures
        ]

    async def get_architecture(
        self,
        architecture_id: str,
        include_file_data: bool = False
    ) -> ArchitectureResponse:
        """Get a specific architecture"""
        architecture = await self.repo.get_by_id(
            architecture_id, 
            include_file_data
        )
        
        if not architecture:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Architecture not found"
            )
        
        return self._to_response(architecture, include_file_data)

    async def toggle_architecture_visibility(
        self,
        architecture_id: str,
        is_visible: bool
    ) -> ArchitectureResponse:
        """Toggle architecture visibility"""
        # If making visible, first hide all other architectures for this study
        if is_visible:
            architecture = await self.repo.get_by_id(architecture_id)
            if not architecture:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Architecture not found"
                )
            
            # Hide all other architectures for this study
            all_architectures = await self.repo.get_by_study_id(
                architecture.hazop_study_id
            )
            for arch in all_architectures:
                if str(arch.id) != architecture_id and arch.is_visible:
                    await self.repo.toggle_visibility(str(arch.id), False)
        
        # Toggle the requested architecture
        updated_architecture = await self.repo.toggle_visibility(
            architecture_id, 
            is_visible
        )
        
        if not updated_architecture:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Architecture not found"
            )
        
        return self._to_response(updated_architecture)

    async def get_visible_architecture(
        self, 
        hazop_study_id: str
    ) -> Optional[ArchitectureResponse]:
        """Get the currently visible architecture for a study"""
        architecture = await self.repo.get_visible_by_study_id(hazop_study_id)
        
        if not architecture:
            return None
        
        return self._to_response(architecture, include_file_data=True)

    async def delete_architecture(self, architecture_id: str) -> dict:
        """Delete an architecture"""
        success = await self.repo.delete(architecture_id)
        
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Architecture not found"
            )
        
        return {"message": "Architecture deleted successfully"}