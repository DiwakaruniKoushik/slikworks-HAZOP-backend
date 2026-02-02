from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, Any
from datetime import datetime
from bson import ObjectId
from pydantic_core import core_schema
from pydantic import GetCoreSchemaHandler

class PyObjectId(ObjectId):
    """
    Custom ObjectId type for Pydantic v2
    """
    
    @classmethod
    def __get_pydantic_core_schema__(
        cls,
        source_type: Any,
        handler: GetCoreSchemaHandler,
    ) -> core_schema.CoreSchema:
        """
        Pydantic v2 validation schema
        """
        def validate_object_id(value: Any) -> ObjectId:
            if isinstance(value, ObjectId):
                return value
            if isinstance(value, str):
                if not ObjectId.is_valid(value):
                    raise ValueError(f"Invalid ObjectId: {value}")
                return ObjectId(value)
            raise TypeError(f"ObjectId expected, got {type(value)}")
        
        return core_schema.union_schema([
            core_schema.is_instance_schema(ObjectId),
            core_schema.no_info_plain_validator_function(validate_object_id),
        ])
    
    @classmethod
    def __get_pydantic_json_schema__(
        cls, 
        core_schema: core_schema.CoreSchema, 
        handler: Any
    ) -> dict[str, Any]:
        """
        JSON schema for OpenAPI docs
        """
        return {
            "type": "string",
            "format": "objectid",
            "description": "MongoDB ObjectId"
        }


class ArchitectureBase(BaseModel):
    """Base model - uses snake_case internally"""
    project_id: str
    hazop_study_id: str
    filename: str
    file_type: str
    file_size: int
    uploaded_by: str
    is_visible: bool = False


class ArchitectureCreate(ArchitectureBase):
    """Create model - snake_case"""
    file_data: str


class ArchitectureUpdate(BaseModel):
    """Update model - snake_case"""
    is_visible: Optional[bool] = None
    filename: Optional[str] = None


class ArchitectureInDB(ArchitectureBase):
    """Database model - snake_case with MongoDB _id"""
    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    file_data: Optional[str] = None
    uploaded_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True,
        json_encoders={
            ObjectId: str,
            PyObjectId: str,
            datetime: lambda v: v.isoformat(),
        }
    )


class ArchitectureResponse(BaseModel):
    """
    Response model for API - camelCase for frontend
    
    This model automatically converts snake_case field names to camelCase
    when serializing to JSON.
    """
    id: str
    project_id: str  # Keep snake_case in Python
    hazop_study_id: str
    filename: str
    file_type: str
    file_size: int
    uploaded_by: str
    is_visible: bool
    uploaded_at: datetime
    updated_at: datetime
    file_data: Optional[str] = None

    model_config = ConfigDict(
        from_attributes=True,
        # ✅ This is the key: alias_generator converts snake_case to camelCase
        alias_generator=lambda field_name: ''.join(
            word.capitalize() if i > 0 else word
            for i, word in enumerate(field_name.split('_'))
        ),
        populate_by_name=True,
        # ✅ Serialize using aliases (camelCase)
        by_alias=True
    )