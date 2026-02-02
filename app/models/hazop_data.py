# app/models/hazop_data.py

"""
HAZOP Data Models with Pydantic v2
Supports both camelCase (frontend) and snake_case (backend)
"""

from pydantic import BaseModel, Field, ConfigDict, GetCoreSchemaHandler
from pydantic_core import core_schema
from typing import Optional, List, Literal, Any
from datetime import datetime
from bson import ObjectId

# ============================================================================
# PyObjectId for Pydantic v2
# ============================================================================

class PyObjectId(ObjectId):
    """Custom ObjectId type for Pydantic v2"""
    
    @classmethod
    def __get_pydantic_core_schema__(
        cls,
        source_type: Any,
        handler: GetCoreSchemaHandler,
    ) -> core_schema.CoreSchema:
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
        return {"type": "string", "format": "objectid"}

# ============================================================================
# Helper Function for camelCase Conversion
# ============================================================================

def to_camel(string: str) -> str:
    """Convert snake_case to camelCase"""
    components = string.split('_')
    return components[0] + ''.join(x.title() for x in components[1:])

# ============================================================================
# Function Models
# ============================================================================

class FunctionCreate(BaseModel):
    """Function creation - ONLY fields user provides (no project_id/hazop_study_id)"""
    function_id: str = Field(alias="functionId")
    name: str
    description: Optional[str] = None
    
    model_config = ConfigDict(populate_by_name=True)

class FunctionBase(BaseModel):
    """Base function fields - ALL fields including context"""
    project_id: str
    hazop_study_id: str
    function_id: str
    name: str
    description: Optional[str] = None
    order: Optional[int] = None

class FunctionUpdate(BaseModel):
    """Function update"""
    function_id: Optional[str] = Field(None, alias="functionId")
    name: Optional[str] = None
    description: Optional[str] = None
    order: Optional[int] = None
    
    model_config = ConfigDict(populate_by_name=True)

class FunctionInDB(FunctionBase):
    """Function in database - snake_case"""
    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    upload_method: Literal["manual", "image", "excel"] = "manual"
    uploaded_by: Optional[str] = None

    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True,
        json_encoders={ObjectId: str, PyObjectId: str}
    )

class FunctionResponse(BaseModel):
    """Function response - returns camelCase"""
    id: str
    project_id: str
    hazop_study_id: str
    function_id: str
    name: str
    description: Optional[str] = None
    order: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    upload_method: str
    uploaded_by: Optional[str] = None

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True
    )

# ============================================================================
# Guideword Models
# ============================================================================

class GuidewordCreate(BaseModel):
    """Guideword creation - ONLY fields user provides"""
    guideword_id: str = Field(alias="guidewordId")
    name: str
    description: Optional[str] = None
    
    model_config = ConfigDict(populate_by_name=True)

class GuidewordBase(BaseModel):
    """Base guideword fields - ALL fields including context"""
    project_id: str
    hazop_study_id: str
    guideword_id: str
    name: str
    description: Optional[str] = None
    order: Optional[int] = None

class GuidewordUpdate(BaseModel):
    """Guideword update"""
    guideword_id: Optional[str] = Field(None, alias="guidewordId")
    name: Optional[str] = None
    description: Optional[str] = None
    order: Optional[int] = None
    
    model_config = ConfigDict(populate_by_name=True)

class GuidewordInDB(GuidewordBase):
    """Guideword in database - snake_case"""
    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    upload_method: Literal["manual", "image", "excel"] = "manual"
    uploaded_by: Optional[str] = None

    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True,
        json_encoders={ObjectId: str, PyObjectId: str}
    )

class GuidewordResponse(BaseModel):
    """Guideword response - returns camelCase"""
    id: str
    project_id: str
    hazop_study_id: str
    guideword_id: str
    name: str
    description: Optional[str] = None
    order: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    upload_method: str
    uploaded_by: Optional[str] = None

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True
    )

# ============================================================================
# Hazard Models
# ============================================================================

class HazardCreate(BaseModel):
    """Hazard creation - ONLY fields user provides"""
    hazard_id: str = Field(alias="hazardId")
    name: str
    description: Optional[str] = None
    severity: Optional[str] = "Medium"
    
    model_config = ConfigDict(populate_by_name=True)

class HazardBase(BaseModel):
    """Base hazard fields - ALL fields including context"""
    project_id: str
    hazop_study_id: str
    hazard_id: str
    name: str
    description: Optional[str] = None
    severity: Optional[str] = "Medium"
    order: Optional[int] = None

class HazardUpdate(BaseModel):
    """Hazard update"""
    hazard_id: Optional[str] = Field(None, alias="hazardId")
    name: Optional[str] = None
    description: Optional[str] = None
    severity: Optional[str] = None
    order: Optional[int] = None
    
    model_config = ConfigDict(populate_by_name=True)

class HazardInDB(HazardBase):
    """Hazard in database - snake_case"""
    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    upload_method: Literal["manual", "image", "excel"] = "manual"
    uploaded_by: Optional[str] = None

    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True,
        json_encoders={ObjectId: str, PyObjectId: str}
    )

class HazardResponse(BaseModel):
    """Hazard response - returns camelCase"""
    id: str
    project_id: str
    hazop_study_id: str
    hazard_id: str
    name: str
    description: Optional[str] = None
    severity: Optional[str] = None
    order: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    upload_method: str
    uploaded_by: Optional[str] = None

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True
    )

# ============================================================================
# Bulk Upload Models
# ============================================================================

class BulkUploadResponse(BaseModel):
    """Bulk upload response - returns camelCase"""
    success: bool = True
    data_type: str
    count: int
    items: List[dict]
    message: str = "Upload successful"
    
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True
    )